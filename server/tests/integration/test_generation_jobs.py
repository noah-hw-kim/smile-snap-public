"""Worker idempotency and failure handling against real Postgres (Gemini mocked)."""

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import func, select

from db_models import DiaryEntryModel, GenerationJobModel, PhotoModel
from services import generation_services
from services.generation_services import create_generation_job, process_generation_job

CONTEXT = {"location": {"city": "Seoul"}, "weather": {"weather": "clear", "temperature": 3}}


@pytest.fixture
def gemini(monkeypatch):
    mock = AsyncMock(return_value="A quiet, clear evening.")
    monkeypatch.setattr(generation_services, "generate_diary_entry", mock)
    return mock


async def _entry_count(db) -> int:
    return (await db.execute(select(func.count()).select_from(DiaryEntryModel))).scalar_one()


async def test_duplicate_delivery_creates_exactly_one_entry(db_session, seed, gemini):
    job = await create_generation_job(db_session, seed["a"], seed["photo"], CONTEXT)
    before = await _entry_count(db_session)

    await process_generation_job(db_session, job.job_id, final_attempt=False)
    await process_generation_job(db_session, job.job_id, final_attempt=False)  # SQS redelivery

    assert await _entry_count(db_session) == before + 1
    assert gemini.await_count == 1
    entry = await db_session.get(DiaryEntryModel, job.job_id)
    assert entry.content == "A quiet, clear evening."
    assert entry.location == CONTEXT["location"]
    assert (await db_session.get(GenerationJobModel, job.job_id)).status == "ready"


async def test_job_for_deleted_photo_is_skipped(db_session, seed, gemini):
    job = await create_generation_job(db_session, seed["a"], seed["photo"], CONTEXT)
    await db_session.delete(await db_session.get(PhotoModel, seed["photo"]))
    await db_session.commit()
    db_session.expunge_all()  # the worker uses a fresh session per message
    assert await db_session.get(GenerationJobModel, job.job_id) is None  # cascaded with the photo

    await process_generation_job(db_session, job.job_id, final_attempt=False)

    gemini.assert_not_awaited()


@pytest.mark.parametrize("final_attempt,expected_status", [(False, "pending"), (True, "failed")])
async def test_failure_marks_failed_only_on_final_attempt(db_session, seed, gemini, final_attempt, expected_status):
    gemini.side_effect = RuntimeError("Gemini 429")
    job = await create_generation_job(db_session, seed["a"], seed["photo"], CONTEXT)

    with pytest.raises(RuntimeError):
        await process_generation_job(db_session, job.job_id, final_attempt=final_attempt)

    db_session.expunge_all()
    assert (await db_session.get(GenerationJobModel, job.job_id)).status == expected_status
