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
    # the demo key's limits per address (PM, 15 Dec): named, with their defaults in the comment
    text = (DEPLOY / ".env.prod.example").read_text()
    assert "DEMO_RATE_LIMIT_PER_MINUTE=" in pairs and "DEMO_REQUESTS_PER_DAY=" in pairs
    assert "60 a minute and 1,500 a day" in text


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


def test_the_database_loads_the_tuned_conf_read_only():
    # P2 (PM, 10 Dec): the CPX32's Postgres sizes live in deploy/postgresql.conf, mounted
    # read-only and loaded as the config file; about 80 pooled connections at the worst moment
    yaml = pytest.importorskip("yaml")
    db = yaml.safe_load((DEPLOY / "compose.prod.yml").read_text())["services"]["db"]
    assert db["command"] == ["postgres", "-c", "config_file=/etc/postgresql/postgresql.conf"]
    assert "./postgresql.conf:/etc/postgresql/postgresql.conf:ro" in db["volumes"]
    conf = dict(re.findall(r"^(\w+)\s*=\s*(\S+)", (DEPLOY / "postgresql.conf").read_text(), re.M))
    assert conf["listen_addresses"] == "'*'"  # the compose network only: db publishes no port
    assert int(conf["max_connections"]) >= 100 and conf["shared_buffers"] == "2GB"
    assert conf["random_page_cost"] == "1.1" and conf["work_mem"] == "16MB"


def test_staging_publishes_only_loopback_and_keeps_its_env_file_out_of_git():
    staging = (DEPLOY / "compose.staging.yml").read_text()
    ports = re.findall(r'^\s*-\s*"([^"]+:\d+)"', staging, re.M)
    assert ports and all(p.startswith("127.0.0.1:") for p in ports), ports
    assert "env_file: !override .env.staging" in staging
    ignore = (DEPLOY.parent / ".gitignore").read_text()
    assert re.search(r"^\.env\.\*$|^deploy/\.env\.staging$|^\.env\*$", ignore, re.M), "env ignored"


def test_staging_never_starts_an_sec_reader_by_default_and_production_always_does():
    # PM, 14 Dec: one SEC reader per IP. Staging's scheduler beside this Mac's jobs got the halt;
    # its readers start only with --profile sec-readers. Production's are always on.
    staging = (DEPLOY / "compose.staging.yml").read_text()
    for service in ("scheduler", "current8k"):
        block = re.search(rf"^  {service}:\n((?:    .*\n)+)", staging, re.M)
        assert block and 'profiles: ["sec-readers"]' in block.group(1), service
    # app, migrate and caddy start with a plain up
    opt_in = re.findall(r"^  (\w+):\n(?:    .*\n)*?    profiles:", staging, re.M)
    assert opt_in == ["scheduler", "current8k"]
    assert "profiles:" not in (DEPLOY / "compose.prod.yml").read_text()


def test_the_backup_runs_nightly_and_its_freshness_check_hourly():
    # P4 (PM, 11 Dec): a failed nightly alerts from the run itself, a missing one from the check
    units = DEPLOY / "systemd"
    run = (units / "provenance-backup.service").read_text()
    chk = (units / "provenance-backup-check.service").read_text()
    assert "ExecStart=/usr/bin/python3 /opt/provenance/deploy/backup_prod.py\n" in run
    assert "deploy/backup_prod.py --check" in chk
    for unit in (run, chk):
        assert "EnvironmentFile=/opt/provenance/deploy/.env.prod" in unit
    assert "OnCalendar=*-*-* 02:30:00 UTC" in (units / "provenance-backup.timer").read_text()
    assert "OnCalendar=hourly" in (units / "provenance-backup-check.timer").read_text()
    example = (DEPLOY / ".env.prod.example").read_text()
    for name in ("STORAGE_BOX_TARGET", "STORAGE_BOX_PORT", "STORAGE_BOX_SSH_KEY",
                 "ALERT_WEBHOOK_URL"):  # fmt: skip
        assert f"\n{name}=\n" in example


def test_every_log_is_rotated(tmp_path):
    # P5 (PM, 10 Dec): every container's log is capped (json-file), and the host's backup log is
    # rotated by logrotate (deploy/logrotate/provenance)
    yaml = pytest.importorskip("yaml")
    compose = yaml.safe_load((DEPLOY / "compose.prod.yml").read_text())
    for name, svc in compose["services"].items():
        logging = svc.get("logging") or {}
        opts = logging.get("options") or {}
        assert logging.get("driver") == "json-file" and opts.get("max-size") and opts.get(
            "max-file"), name  # fmt: skip
    rule = (DEPLOY / "logrotate" / "provenance").read_text()
    assert "/var/log/provenance-backup.log" in rule
    for word in ("weekly", "rotate", "compress", "missingok", "copytruncate"):
        assert word in rule, word


def test_every_name_the_backup_scripts_read_is_in_the_example():
    # P7: BACKUP_PASSPHRASE_FILE (added with encryption) was read by backup_prod.py but missing
    # from the example, so an owner filling in the example would meet it only as a failed night
    example = (DEPLOY / ".env.prod.example").read_text()
    for script in ("backup_prod.py",):  # restore_drill.py reads its settings through it
        text = (DEPLOY / script).read_text()
        names = set(re.findall(r"""(?:env|environ\.get|environ\[)\(?["']([A-Z][A-Z0-9_]+)["']""",
                               text))  # fmt: skip
        assert names, script
        missing = sorted(n for n in names if f"\n{n}=\n" not in example)
        assert not missing, f"{script} reads {missing}, not in deploy/.env.prod.example"


def test_the_image_makes_every_folder_the_jobs_write_to():
    # P7/G-1d (11 Dec): the containers run as appuser and /app belongs to root, so a relative
    # cache or download folder the image does not make cannot be created: the daily connections
    # job's insider data sets (SEC_BULK_DIR) failed with "Permission denied" (checked in the image)
    from app.core.config import Settings

    docker = (DEPLOY / "Dockerfile").read_text()
    made = re.search(r"RUN mkdir -p ([^&]+)&& chown appuser ([^\n]+)", docker.replace("\\\n", ""))
    assert made, "the Dockerfile's mkdir/chown line"
    created, owned = made.group(1).split(), made.group(2).split()
    for name in ("sec_cache_dir", "sec_bulk_dir", "markets_cache_dir", "news_cache_dir"):
        folder = Settings.model_fields[name].default
        assert not folder.startswith("/"), name
        path = f"/app/{folder}"
        assert path in created and path in owned, f"{name}: the image must make and own {path}"
