import json
import logging

from app.core.logging import JsonFormatter


def test_websocket_query_tokens_are_redacted_from_application_logs():
    token = "eyJhbGciOiJIUzI1NiJ9.synthetic-signature"
    record = logging.LogRecord(
        "uvicorn.error",
        logging.INFO,
        "",
        0,
        'WebSocket /api/v1/ws/classrooms/123?token=%s [accepted]',
        (token,),
        None,
    )

    payload = json.loads(JsonFormatter().format(record))

    assert token not in payload["message"]
    assert "token=[REDACTED]" in payload["message"]
