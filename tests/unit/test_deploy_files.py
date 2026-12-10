"""P1 (PM, 10 Dec): the production deploy files pin every image by digest, run the app as a
non-root user with two workers behind one proxy, publish no database port, and keep no secret
values (deploy/.env.prod.example lists names only)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"


def test_every_image_is_pinned_by_digest():
    compose = (DEPLOY / "compose.prod.yml").read_text()
    images = re.findall(r"^\s*image:\s*(\S+)", compose, re.M)
    pulled = [i for i in images if not i.startswith("provenance:")]  # the app is built here
    assert pulled and all(re.search(r"@sha256:[0-9a-f]{64}$", i) for i in pulled), pulled
    docker = (DEPLOY / "Dockerfile").read_text()
    assert re.search(r"^ARG PYTHON_IMAGE=\S+@sha256:[0-9a-f]{64}$", docker, re.M)
    assert all(f.strip() in ("FROM ${PYTHON_IMAGE} AS build", "FROM ${PYTHON_IMAGE} AS runtime")
               for f in re.findall(r"^FROM .*$", docker, re.M))  # fmt: skip


def test_the_app_runs_non_root_with_two_workers_behind_one_proxy():
    docker = (DEPLOY / "Dockerfile").read_text()
    assert re.search(r"^USER appuser$", docker, re.M)
    compose = (DEPLOY / "compose.prod.yml").read_text()
    app = compose.split("\n  app:\n", 1)[1].split("\n  scheduler:", 1)[0]
    assert '"--workers", "2"' in app and "expose:" in app and "ports:" not in app
    assert 'TRUSTED_PROXY_HOPS: "1"' in compose and "APP_ENV: production" in compose
    db = compose.split("\n  db:\n", 1)[1].split("\n  migrate:", 1)[0]
    assert "ports:" not in db  # the database is reached on the compose network only


def test_the_env_example_has_names_and_no_values():
    lines = (DEPLOY / ".env.prod.example").read_text().splitlines()
    pairs = [line for line in lines if line.strip() and not line.startswith("#")]
    assert pairs and all(re.fullmatch(r"[A-Z][A-Z0-9_]*=", line) for line in pairs), [
        line for line in pairs if not re.fullmatch(r"[A-Z][A-Z0-9_]*=", line)
    ]
    for name in ("PUBLIC_BASE_URL", "ADMIN_TOKEN", "SEC_USER_AGENT", "POSTGRES_PASSWORD",
                 "API_KEY_PEPPER", "WEBHOOK_SIGNING_SECRET", "SITE_DOMAIN"):  # fmt: skip
        assert f"{name}=" in pairs


SEC_SERVICES = ("app", "scheduler", "current8k")  # every service that runs SEC-reading code


def test_every_sec_reader_shares_one_mounted_sec_state():
    # PM, P1: per-container home directories would give each container its own 4/s budget and
    # its own halt file; all of them mount one volume and point the rate file into it
    yaml = pytest.importorskip("yaml")
    compose = yaml.safe_load((DEPLOY / "compose.prod.yml").read_text())
    assert "secstate" in compose["volumes"]
    for name in SEC_SERVICES:
        svc = compose["services"][name]
        env = svc["environment"]
        state = env["SEC_STATE_DIR"]
        assert f"secstate:{state}" in svc["volumes"], name
        assert env["SEC_RATE_FILE"].rsplit("/", 1)[0] == state, name
