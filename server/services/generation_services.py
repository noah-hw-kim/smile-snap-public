"""Async diary generation: jobs are queued on SQS and processed by the same Lambda function.

Delivery is at-least-once, so processing is idempotent: a job's id becomes the entry's
entry_id (the primary key rejects a second insert), and non-pending jobs are skipped.
"""

import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings, sqs_client
from database import AsyncSessionLocal
from db_models import DiaryEntryModel, GenerationJobModel, PhotoModel
from services.api_services import generate_diary_entry
from services.db_services import get_diary_entry_by_id

logger = logging.getLogger(__name__)

# Must match maxReceiveCount in infra/sqs.tf: the attempt that reaches it is the last one.
MAX_RECEIVES = 3
RETRY_BACKOFF_SECONDS = 15  # multiplied by the attempt number


async def create_generation_job(db: AsyncSession, user_id: str, photo_id: str, context: dict) -> GenerationJobModel:
    """Persist a pending job with the request-time location/weather context."""
    job = GenerationJobModel(
        job_id=str(uuid.uuid4()),
        user_id=user_id,
        photo_id=photo_id,
        status="pending",
        location=context.get("location"),
        weather=context.get("weather"),
    )
    db.add(job)
    await db.commit()
    return job


async def enqueue_generation_job(job_id: str) -> None:
    await asyncio.to_thread(
        sqs_client.send_message,
        QueueUrl=settings.GENERATION_QUEUE_URL,
        MessageBody=json.dumps({"jobId": job_id}),
    )


async def mark_job_failed(db: AsyncSession, job: GenerationJobModel) -> None:
    job.status = "failed"
    job.updated_at = datetime.now(timezone.utc)
    await db.commit()


async def process_generation_job(db: AsyncSession, job_id: str, final_attempt: bool) -> None:
    """Generate and save the entry for a pending job. Safe to run more than once per job."""
    job = await db.get(GenerationJobModel, job_id)
    photo = await db.get(PhotoModel, job.photo_id) if job else None
    if job is None or photo is None or job.status != "pending":
        # Duplicate delivery, or the photo (and its job, via cascade) was deleted mid-flight.
        logger.info("Skipping generation job %s (status=%s)", job_id, job.status if job else "missing")
        return

    try:
        content = await generate_diary_entry(photo.file_path, job.location, job.weather)
    except Exception:
        if final_attempt:
            await mark_job_failed(db, job)
            logger.error("Generation job %s failed on final attempt", job_id)
        raise

    now = datetime.now(timezone.utc)
    await db.execute(
        insert(DiaryEntryModel)
        .values(
            entry_id=job.job_id,
            user_id=job.user_id,
            file_path=photo.file_path,
            content=content,
            location=job.location,
            weather=job.weather,
            mode="auto",
            created_at=now,
        )
        .on_conflict_do_nothing(index_elements=["entry_id"])
    )
    job.status = "ready"
    job.updated_at = now
    await db.commit()  # entry insert and status change commit together
    logger.info(
        "Generation job %s ready time_to_ready_ms=%.1f",
        job_id,
        (now - job.created_at).total_seconds() * 1000,
    )


async def get_generation_job(db: AsyncSession, job_id: str) -> Optional[GenerationJobModel]:
    return await db.get(GenerationJobModel, job_id)


async def generation_job_response(db: AsyncSession, job: GenerationJobModel) -> dict:
    entry = await get_diary_entry_by_id(db, job.job_id, job.user_id) if job.status == "ready" else None
    return {"jobId": job.job_id, "status": job.status, "entry": entry}


async def _process_record(job_id: str, final_attempt: bool) -> None:
    async with AsyncSessionLocal() as db:
        await process_generation_job(db, job_id, final_attempt)


def _event_loop() -> asyncio.AbstractEventLoop:
    """Reuse the loop Mangum keeps for HTTP requests (it would break if we closed it)."""
    try:
        return asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        return loop


def handle_sqs_event(event: dict) -> None:
    """Lambda entry point for SQS events (batch size 1). Raising tells SQS to retry the message."""
    for record in event["Records"]:
        job_id = json.loads(record["body"])["jobId"]
        attempt = int(record["attributes"]["ApproximateReceiveCount"])
        final_attempt = attempt >= MAX_RECEIVES
        try:
            _event_loop().run_until_complete(_process_record(job_id, final_attempt))
        except Exception:
            if not final_attempt:
                # Retry sooner than the queue's 360 s visibility timeout.
                sqs_client.change_message_visibility(
                    QueueUrl=settings.GENERATION_QUEUE_URL,
                    ReceiptHandle=record["receiptHandle"],
                    VisibilityTimeout=RETRY_BACKOFF_SECONDS * attempt,
                )
            logger.exception("Generation job %s attempt %d failed", job_id, attempt)
            raise
