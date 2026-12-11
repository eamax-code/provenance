"""P1 (PM, 10 Dec): the app refuses to start in production with an unsafe configuration. Each bad
setting is refused on its own; a complete production configuration starts. No value is ever
echoed in the message."""

from __future__ import annotations

import pytest

from app.core.config import Settings

GOOD = {
    "app_env": "production",
    "public_base_url": "https://provenance.example.org",
    "admin_token": "a" * 32,
    "log_level": "INFO",
    "sec_user_agent": "Provenance/1.0 contact=ops@provenance-data.org",
    "api_key_pepper": "p" * 32,
    "webhook_signing_secret": "w" * 32,
    "database_url": "sqlite:///./guard.sqlite3",
    "email_provider": "smtp",
    "sec_state_dir": "/var/lib/provenance/sec-state",
    "sec_rate_file": "/var/lib/provenance/sec-state/sec-rate",
    "sec_max_requests_per_second": 4.0,  # the test suite's environment sets 0
}


@pytest.fixture(autouse=True)
def state_volume_is_mounted(monkeypatch):
    # in production the SEC state directory is a volume shared by every container (P1, PM)
    import os
    from pathlib import Path

    real, state = os.path.ismount, Path(GOOD["sec_state_dir"]).resolve()  # /private/var on macOS
    monkeypatch.setattr(os.path, "ismount", lambda p: Path(p) == state or real(p))


def settings(**over) -> Settings:
    return Settings(_env_file=None, **{**GOOD, **over})


def test_a_complete_production_configuration_has_no_fatal_problem():
    assert settings().fatal_problems() == []


@pytest.mark.parametrize(
    ("over", "says"),
    [
        ({"public_base_url": "http://provenance.example.org"}, "PUBLIC_BASE_URL"),
        ({"public_base_url": ""}, "PUBLIC_BASE_URL"),
        ({"admin_token": "short"}, "ADMIN_TOKEN"),
        ({"log_level": "DEBUG"}, "LOG_LEVEL"),
        ({"log_level": "debug"}, "LOG_LEVEL"),
        ({"sec_user_agent": ""}, "SEC_USER_AGENT"),
        ({"sec_user_agent": "Provenance/1.0"}, "SEC_USER_AGENT"),
        ({"sec_user_agent": "Provenance/1.0 contact=ops@example.com"}, "SEC_USER_AGENT"),
        # the SEC fair-access state shared by every container (one 4/s budget, one halt file)
        ({"sec_state_dir": ""}, "SEC_STATE_DIR"),
        ({"sec_state_dir": "/tmp"}, "SEC_STATE_DIR"),  # not a mounted volume
        ({"sec_rate_file": "~/.cache/provenance/sec-rate"}, "SEC_RATE_FILE"),
        # 0 turns the machine limiter off, and with it the halt file (P5, 11 Dec)
        ({"sec_max_requests_per_second": 0}, "SEC_MAX_REQUESTS_PER_SECOND"),
    ],
)
def test_each_unsafe_production_setting_is_refused_at_startup(over, says):
    from app.main import create_app  # imported here: app.main at collection caches settings

    s = settings(**over)
    problems = s.fatal_problems()
    assert any(says in p for p in problems), problems
    with pytest.raises(RuntimeError, match=says):
        create_app(s)
    secret = over.get("admin_token") or ""
    assert not secret or all(secret not in p for p in problems)  # never echoed


def test_an_empty_admin_token_disables_the_admin_routes_and_starts():
    assert settings(admin_token="").fatal_problems() == []


def test_outside_production_the_same_settings_start():
    s = settings(app_env="development", public_base_url="", admin_token="", log_level="DEBUG",
                 sec_user_agent="")  # fmt: skip
    assert s.fatal_problems() == []


def test_every_job_refuses_an_unsafe_production_configuration(monkeypatch):
    # the scheduler and the 8-K poller start through scripts/_bootstrap.py, not create_app
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    import _bootstrap

    monkeypatch.setattr(_bootstrap, "get_settings", lambda: settings(sec_state_dir=""))
    with pytest.raises(SystemExit) as exc:
        _bootstrap.bootstrap(check_schema=False)
    assert exc.value.code == 2
