"""One SEC request budget per machine, shared across processes, with a shared back-off."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services import sec_client
from app.services.sec_client import MachineLimiter, _immutable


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
