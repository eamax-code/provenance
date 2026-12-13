"""One SEC request budget per machine, shared across processes, with a shared back-off."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import sec_client
from app.services.sec_client import MachineLimiter, _immutable

FIXTURES = Path(__file__).parents[1] / "fixtures"
# SEC's rate-limit page carries this title (its wording, not a captured copy)
RATE_PAGE = b"<html><title>SEC.gov | Request Rate Threshold Exceeded</title></html>"


class FakeClock:
    """Time that moves only when the code sleeps: the tests assert the spacing the limiter asks
    for, not wall time, so a loaded machine cannot fail them."""

    def __init__(self) -> None:
        self.now, self.slept = 1_000.0, []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


@pytest.fixture
def clock(monkeypatch):
    c = FakeClock()
    monkeypatch.setattr(sec_client, "time", SimpleNamespace(time=c.time, sleep=c.sleep))
    return c


def test_interval_is_shared_through_the_file(tmp_path, clock):
    path = tmp_path / "rate"
    a, b = MachineLimiter(path, 2), MachineLimiter(path, 2)  # two processes, one file
    for limiter in (a, b, a, b, a):
        limiter.wait()
    # the first request goes at once; each later one, from either process, waits 1/2 s
    assert clock.slept == pytest.approx([0.5] * 4)


def test_no_process_goes_above_four_a_second_whatever_it_asks(tmp_path, clock):
    limiter = MachineLimiter(tmp_path / "rate", 20)  # asks for 20 a second
    for _ in range(3):
        limiter.wait()
    assert clock.slept == pytest.approx([0.25] * 2)  # held at MACHINE_MAX_PER_SECOND


def test_a_second_403_within_24_hours_halts_every_process(tmp_path, clock):
    path = tmp_path / "rate"
    MachineLimiter(path, 2).forbidden()  # the first 403: a 10-minute pause, no halt
    other = MachineLimiter(path, 2)  # another process sharing the file
    other.wait()
    assert clock.slept == pytest.approx([sec_client.FORBIDDEN_PAUSE_SECONDS])
    clock.now += 23 * 3600  # a second 403 within 24 hours
    MachineLimiter(path, 2).forbidden()
    with pytest.raises(sec_client.SecHalted):
        other.wait()  # every process stops until the halt file is removed by hand
    (tmp_path / "rate.halt").unlink()
    other.wait()


def test_403s_more_than_24_hours_apart_only_pause(tmp_path, clock):
    path = tmp_path / "rate"
    MachineLimiter(path, 2).forbidden()
    clock.now += 25 * 3600
    MachineLimiter(path, 2).forbidden()
    assert not (tmp_path / "rate.halt").exists()
    MachineLimiter(path, 2).wait()  # paused, not halted


def test_only_a_rate_403_pauses_or_counts(tmp_path, clock):
    # 14 Dec: an unpublished daily index answered S3's AccessDenied, was counted as a rate 403,
    # and halted staging. Only SEC's rate page pauses and counts toward the halt.
    path = tmp_path / "rate"
    missing = (FIXTURES / "sec_403_access_denied.xml").read_bytes()  # the real body
    assert MachineLimiter(path, 2).on_403("https://www.sec.gov/a.idx", missing) is False
    assert MachineLimiter(path, 2).on_403("https://www.sec.gov/b.idx", missing) is False
    MachineLimiter(path, 2).wait()
    assert clock.slept == [] and not (tmp_path / "rate.403").exists()
    assert MachineLimiter(path, 2).on_403("https://www.sec.gov/c", RATE_PAGE) is True
    assert len((tmp_path / "rate.403").read_text().split()) == 1
    MachineLimiter(path, 2).wait()
    assert clock.slept == pytest.approx([sec_client.FORBIDDEN_PAUSE_SECONDS])


def test_three_unclassified_403s_on_different_urls_within_a_minute_are_a_rate_block(
    tmp_path, clock
):
    # PM, 14 Dec: a change to SEC's page must never let us keep hammering
    path = tmp_path / "rate"
    odd = b"<html>Forbidden</html>"
    for _ in range(4):  # the same URL again and again is one missing object
        assert MachineLimiter(path, 2).on_403("https://www.sec.gov/same", odd) is False
    assert MachineLimiter(path, 2).on_403("https://www.sec.gov/one", odd) is False
    clock.now += 61  # outside the minute: /same and /one no longer count
    assert MachineLimiter(path, 2).on_403("https://www.sec.gov/two", odd) is False
    assert MachineLimiter(path, 2).on_403("https://www.sec.gov/three", odd) is False
    assert not (tmp_path / "rate.403").exists()
    assert MachineLimiter(path, 2).on_403("https://www.sec.gov/four", odd) is True  # 3 in 60 s
    assert len((tmp_path / "rate.403").read_text().split()) == 1


def test_ten_missing_objects_on_different_urls_within_a_minute_are_a_rate_block(tmp_path, clock):
    # PM, 14 Dec: a normal run sees a handful of missing objects; a burst means trouble at SEC's
    # edge, and stopping is the safe failure. Counted apart from the unclassified 403s.
    path = tmp_path / "rate"
    missing = (FIXTURES / "sec_403_access_denied.xml").read_bytes()
    for _ in range(12):  # one URL again and again is one missing object
        assert MachineLimiter(path, 2).on_403("https://www.sec.gov/same.idx", missing) is False
    for i in range(8):
        assert MachineLimiter(path, 2).on_403(f"https://www.sec.gov/{i}.idx", missing) is False
    odd = b"<html>Forbidden</html>"  # unclassified 403s do not add to the missing count
    for i in range(2):
        assert MachineLimiter(path, 2).on_403(f"https://www.sec.gov/u{i}", odd) is False
    clock.now += 61  # outside the minute: start again
    for i in range(9):
        assert MachineLimiter(path, 2).on_403(f"https://www.sec.gov/n{i}.idx", missing) is False
    assert not (tmp_path / "rate.403").exists()
    assert MachineLimiter(path, 2).on_403("https://www.sec.gov/n9.idx", missing) is True  # 10th
    assert len((tmp_path / "rate.403").read_text().split()) == 1


def test_a_403_is_classified_by_its_body():
    real = (FIXTURES / "sec_403_access_denied.xml").read_bytes()
    assert sec_client.classify_403(real) == "missing"
    assert sec_client.classify_403(RATE_PAGE) == "rate"
    undeclared = b"Your Request Originates from an Undeclared Automated Tool"
    assert sec_client.classify_403(undeclared) == "rate"
    assert sec_client.classify_403(b"") == "unclassified"


def test_pause_holds_every_user_of_the_file(tmp_path, clock):
    path = tmp_path / "rate"
    MachineLimiter(path, 100).pause(0.2)
    MachineLimiter(path, 100).wait()  # another process sharing the file
    assert clock.slept == pytest.approx([0.2])


def test_only_filed_documents_are_served_from_cache_without_asking():
    assert _immutable("https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/a.htm")
    assert _immutable(
        "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/"
        "0000320193-24-000123-index.html"
    )
    assert not _immutable("https://data.sec.gov/submissions/CIK0000320193.json")
    assert not _immutable("https://www.sec.gov/Archives/edgar/daily-index/2026/QTR4/")
