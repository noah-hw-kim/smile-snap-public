"""Lambda entry point routes SQS events to the worker and everything else to Mangum."""

from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture
def main_module():
    with patch("firebase_admin.credentials.Certificate"), patch("firebase_admin.initialize_app"):
        import main
    return main


def test_sqs_event_goes_to_generation_worker(main_module, monkeypatch):
    worker, http = MagicMock(), MagicMock()
    monkeypatch.setattr(main_module, "handle_sqs_event", worker)
    monkeypatch.setattr(main_module, "_http_handler", http)
    event = {"Records": [{"eventSource": "aws:sqs", "body": "{}"}]}

    main_module.handler(event, None)

    worker.assert_called_once_with(event)
    http.assert_not_called()


def test_http_event_goes_to_mangum(main_module, monkeypatch):
    worker, http = MagicMock(), MagicMock(return_value={"statusCode": 200})
    monkeypatch.setattr(main_module, "handle_sqs_event", worker)
    monkeypatch.setattr(main_module, "_http_handler", http)
    event = {"version": "2.0", "requestContext": {"http": {"method": "GET"}}}

    assert main_module.handler(event, "ctx") == {"statusCode": 200}
    http.assert_called_once_with(event, "ctx")
    worker.assert_not_called()
