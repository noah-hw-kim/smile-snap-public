"""SQS event handling: retry signalling and backoff (DB and Gemini mocked)."""

import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from services import generation_services


def _event(attempt: int) -> dict:
    return {
        "Records": [
            {
                "eventSource": "aws:sqs",
                "body": json.dumps({"jobId": "job-1"}),
                "receiptHandle": "rh-1",
                "attributes": {"ApproximateReceiveCount": str(attempt)},
            }
        ]
    }


@pytest.fixture
def sqs(monkeypatch):
    client = MagicMock()
    monkeypatch.setattr(generation_services, "sqs_client", client)
    return client


def test_success_processes_job_without_backoff(monkeypatch, sqs):
    process = AsyncMock()
    monkeypatch.setattr(generation_services, "_process_record", process)

    generation_services.handle_sqs_event(_event(attempt=1))

    process.assert_awaited_once_with("job-1", False)
    sqs.change_message_visibility.assert_not_called()


def test_non_final_failure_sets_backoff_and_raises(monkeypatch, sqs):
    monkeypatch.setattr(generation_services, "_process_record", AsyncMock(side_effect=RuntimeError("boom")))

    with pytest.raises(RuntimeError):
        generation_services.handle_sqs_event(_event(attempt=2))

    sqs.change_message_visibility.assert_called_once()
    assert sqs.change_message_visibility.call_args.kwargs["VisibilityTimeout"] == 30


def test_final_failure_raises_without_backoff_so_message_goes_to_dlq(monkeypatch, sqs):
    process = AsyncMock(side_effect=RuntimeError("boom"))
    monkeypatch.setattr(generation_services, "_process_record", process)

    with pytest.raises(RuntimeError):
        generation_services.handle_sqs_event(_event(attempt=generation_services.MAX_RECEIVES))

    process.assert_awaited_once_with("job-1", True)
    sqs.change_message_visibility.assert_not_called()
