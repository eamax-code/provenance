"""P5 (PM, 10 Dec): the logs production writes are one JSON object per line, with a request id,
and carry no API key and no email address. Requests that hold both (a key header, a watch to
an email address, an email in a query string, an error) are run with production's logging
(JSON, INFO), and every line written is read back."""

from __future__ import annotations

import io
import json
import logging
import re

import pytest

from app.core.logging import JsonFormatter, configure_logging

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


@pytest.fixture
def production_logging():
    root = logging.getLogger()
    saved, level = list(root.handlers), root.level
    configure_logging("INFO", json_output=True)  # as LOG_JSON=true LOG_LEVEL=INFO
    buf = io.StringIO()
    for h in root.handlers:
        if isinstance(h.formatter, JsonFormatter):
            h.setStream(buf)  # the handler production writes with, read back here
    yield lambda: [line for line in buf.getvalue().splitlines() if line.strip()]
    root.handlers[:] = saved
    root.setLevel(level)


def test_production_logs_are_json_lines_without_keys_or_emails(
    client, auth, api_key, ingested_aapl, production_logging
):
    # an email in a request body: refused here (email is not configured in tests), logged either way
    to = {"cik": "320193", "destination_type": "email", "destination": "jane.doe@example.org"}
    client.post("/v1/watches", headers=auth, json=to)
    client.get("/v1/companies/320193", headers=auth, params={"q": "ops@example.org"})
    client.get("/v1/companies/320193/filings", headers=auth, params={"limit": 2})
    client.get("/v1/companies/9999999999", headers=auth)  # an error
    client.get("/v1/companies/320193", headers={"X-API-Key": api_key + "x"})  # a bad key
    lines = production_logging()
    requests = []
    for line in lines:
        record = json.loads(line)  # every line is one JSON object
        assert {"ts", "level", "logger", "msg"} <= set(record), record
        assert api_key not in line and (api_key + "x") not in line, "an API key was logged"
        assert not EMAIL.search(line), f"an email address was logged: {record['msg']}"
        if record["msg"] == "request":
            requests.append(record)
    assert len(requests) >= 5
    for r in requests:
        assert r["request_id"] and r["path"].startswith("/v1/") and "?" not in r["path"]
        assert isinstance(r["keyed"], bool) and isinstance(r["status"], int)
    statuses = {r["status"] for r in requests}
    assert 200 in statuses and any(s >= 400 for s in statuses), statuses
