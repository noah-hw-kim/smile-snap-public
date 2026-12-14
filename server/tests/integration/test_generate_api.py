"""POST /screenshots/{photoId}/generate: queued, enqueue failure, and inline (no queue) paths."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from config import settings
from db_models import GenerationJobModel
from routers import screenshots
from services import generation_services

CONTEXT = {"location": {"city": "Seoul"}, "weather": {"weather": "clear", "temperature": 3}}


@pytest.fixture
def externals(monkeypatch):
    """Mock enrichment, Gemini and SQS; Postgres stays real."""
    monkeypatch.setattr(screenshots, "get_contextual_data", AsyncMock(return_value=CONTEXT))
    monkeypatch.setattr(generation_services, "generate_diary_entry", AsyncMock(return_value="Generated."))
    sqs = MagicMock()
    monkeypatch.setattr(generation_services, "sqs_client", sqs)
    return sqs


async def _job_status(db_session, job_id: str) -> str:
    db_session.expunge_all()
    return (await db_session.get(GenerationJobModel, job_id)).status


async def test_queued_generation_returns_202_pending_and_sends_one_message(
    client, act_as, seed, db_session, externals, monkeypatch
):
    monkeypatch.setattr(settings, "GENERATION_QUEUE_URL", "https://sqs.example/queue")
    act_as("a")

    response = await client.post(f"/screenshots/{seed['photo']}/generate")

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "pending" and body["entry"] is None
    externals.send_message.assert_called_once()
    assert body["jobId"] in externals.send_message.call_args.kwargs["MessageBody"]
    assert await _job_status(db_session, body["jobId"]) == "pending"


async def test_enqueue_failure_returns_503_and_marks_job_failed(client, act_as, seed, db_session, externals, monkeypatch):
    monkeypatch.setattr(settings, "GENERATION_QUEUE_URL", "https://sqs.example/queue")
    externals.send_message.side_effect = RuntimeError("SQS unavailable")
    act_as("a")

    response = await client.post(f"/screenshots/{seed['photo']}/generate")

    assert response.status_code == 503
    assert response.json() == {"detail": "Diary generation is temporarily unavailable"}
    db_session.expunge_all()
    jobs = (await db_session.execute(GenerationJobModel.__table__.select())).all()
    assert {j.status for j in jobs if j.job_id != seed["job"]} == {"failed"}


async def test_without_queue_generation_runs_inline_and_returns_entry(client, act_as, seed, externals):
    act_as("a")  # GENERATION_QUEUE_URL is empty in tests

    response = await client.post(f"/screenshots/{seed['photo']}/generate")

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "ready"
    assert body["entry"]["entryId"] == body["jobId"]
    assert body["entry"]["content"] == "Generated."
    externals.send_message.assert_not_called()
