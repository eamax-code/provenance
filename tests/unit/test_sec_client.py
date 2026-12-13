import httpx
import pytest

from app.services.sec_client import SecClient, SecNotFound, SecUnavailable, submissions_url


def test_user_agent_is_required(settings):
    bad = settings.model_copy(update={"sec_user_agent": "nothing"})
    with pytest.raises(ValueError):
        SecClient(bad)


def test_fetch_uses_etag_cache_on_second_call(settings, fake_sec):
    client = SecClient(settings, http=fake_sec.client(), sleep=lambda s: None)
    first = client.fetch_submissions("320193")
    second = client.fetch_submissions("320193")
    assert first.from_cache is False and second.from_cache is True
    assert second.status_code == 304 and second.data == first.data
    assert second.payload_hash == first.payload_hash
    assert first.last_modified is not None and first.last_modified.tzinfo is not None


def test_retries_on_429_and_5xx_then_succeeds(settings, fake_sec):
    sleeps = []
    client = SecClient(settings, http=fake_sec.client(), sleep=sleeps.append)
    fake_sec.fail_statuses = [429, 503]
    resp = client.fetch_submissions("320193")
    assert resp.status_code == 200 and resp.retries == 2
    assert len(sleeps) == 2 and all(s >= 0 for s in sleeps)


def test_gives_up_after_max_retries(settings, fake_sec):
    client = SecClient(settings, http=fake_sec.client(), sleep=lambda s: None)
    fake_sec.fail_statuses = [500, 500, 500, 500]
    with pytest.raises(SecUnavailable):
        client.fetch_submissions("320193")
    # settings.sec_max_retries == 2 -> 3 attempts total
    assert len([c for c in fake_sec.calls if "CIK0000320193" in c]) == 3


def test_404_is_not_retried(settings, fake_sec):
    client = SecClient(settings, http=fake_sec.client(), sleep=lambda s: None)
    with pytest.raises(SecNotFound):
        client.fetch_submissions("999")
    assert fake_sec.calls.count(submissions_url("999")) == 1


def test_network_errors_are_retried(settings):
    attempts = {"n": 0}

    def handler(request):
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise httpx.ConnectError("boom", request=request)
        return httpx.Response(200, json={"cik": "1"})

    client = SecClient(
        settings, http=httpx.Client(transport=httpx.MockTransport(handler)), sleep=lambda s: None
    )
    assert client.get_json("https://data.sec.gov/x.json").data == {"cik": "1"}


def test_retry_after_header_is_respected(settings):
    assert (
        SecClient(
            settings,
            http=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200))),
            sleep=lambda s: None,
        )._backoff(0, "7")
        == 7.0
    )


def test_rate_limiter_enforces_min_interval(settings):
    import time

    from app.services.sec_client import _IntervalLimiter

    limiter = _IntervalLimiter(0.05)
    start = time.monotonic()
    limiter.wait()
    limiter.wait()
    limiter.wait()
    assert time.monotonic() - start >= 0.09


def test_the_halt_file_stops_every_request_whatever_the_rate_setting(settings, fake_sec):
    # PM, 11 Dec: the halt is a safety stop, not part of the rate limiter. With the limiter off
    # (SEC_MAX_REQUESTS_PER_SECOND=0, as in this suite) a halt file still stops every request,
    # and a second 403 within 24 hours still writes it. The suite's state is in its own tmp dir.
    from pathlib import Path

    import pytest

    from app.services.sec_client import SecClient, SecHalted

    assert settings.sec_max_requests_per_second == 0
    rate = Path(settings.sec_rate_file)
    assert str(rate.parent) == settings.sec_state_dir  # never the real ~/.cache state
    halt = rate.with_name(rate.name + ".halt")
    client = SecClient(settings, http=fake_sec.client(), sleep=lambda s: None)
    url = "https://data.sec.gov/submissions/CIK0000320193.json"
    halt.write_text("403 at 1.0; earlier 403 at 0.5\n")
    with pytest.raises(SecHalted):
        client.get_json(url)
    with pytest.raises(SecHalted):
        client.download_file(url, rate.parent / "doc.html")
    assert fake_sec.calls == []
    halt.unlink()
    assert client.get_json(url).data  # removed: reads again
    # two rate 403s within 24 hours write the halt file, the limiter off all the same (a 403
    # counts as a rate 403 only with SEC's rate page: tests/unit/test_sec_403.py)
    fake_sec.add(url + "?again", "<html>Request Rate Threshold Exceeded</html>", status=403)
    for _ in range(2):
        with pytest.raises(Exception):  # noqa: B017 - a 403 surfaces as an SEC error
            client.with_retries(0).get_json(url + "?again")
    assert halt.exists()


def test_a_403_for_a_missing_object_is_not_found_and_never_counts(settings, fake_sec):
    # 14 Dec: SEC answered an unpublished daily index with S3's AccessDenied (the real body is the
    # fixture); counted as a rate 403 it paused every reader and the next 403 halted staging.
    from pathlib import Path

    import pytest

    from app.services.sec_client import SecClient, SecNotFound

    denied = (Path(__file__).parents[1] / "fixtures" / "sec_403_access_denied.xml").read_text()
    rate = Path(settings.sec_rate_file)
    client = SecClient(settings, http=fake_sec.client(), sleep=lambda s: None)
    for i in range(4):
        url = f"https://www.sec.gov/Archives/edgar/daily-index/2026/QTR4/master.2026120{i}.idx"
        fake_sec.add(url, denied, status=403)
        with pytest.raises(SecNotFound) as got:
            client.get_text(url)
        assert got.value.status_code == 403
        with pytest.raises(SecNotFound):
            client.download_file(url, rate.parent / f"index{i}.idx")
    assert not rate.with_name(rate.name + ".403").exists()
    assert not rate.with_name(rate.name + ".halt").exists()
