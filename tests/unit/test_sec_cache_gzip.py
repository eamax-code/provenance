"""The SEC cache is gzipped JSON; entries written before the change (plain .json) still read."""

from __future__ import annotations

import gzip
import json

from app.services.sec_client import SecClient, submissions_url

URL = submissions_url("320193", "https://data.sec.gov")


def test_a_fetch_is_cached_gzipped_and_served_from_it(settings, fake_sec):
    client = SecClient(settings, http=fake_sec.client(), sleep=lambda s: None)
    first = client.fetch_submissions("320193")
    gz = client._cache_path(URL)
    assert gz.name.endswith(".json.gz") and gz.exists()
    assert not client._legacy_cache_path(URL).exists()
    with gzip.open(gz, "rt", encoding="utf-8") as fh:
        assert json.load(fh)["body"] == first.data
    second = client.fetch_submissions("320193")  # conditional request answered from the cache
    assert second.from_cache is True and second.data == first.data


def test_a_legacy_plain_entry_is_read_then_replaced_by_its_gzip(settings, fake_sec):
    client = SecClient(settings, http=fake_sec.client(), sleep=lambda s: None)
    entry = {"body": {"legacy": True}, "etag": None, "payload_hash": "h", "fetched_at": "x"}
    legacy = client._legacy_cache_path(URL)
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_text(json.dumps(entry), "utf-8")
    assert client._cache_read(URL) == entry  # an entry from before the change still serves
    client._cache_write(URL, {**entry, "body": {"legacy": False}})
    assert not legacy.exists()  # no stale plain copy left behind
    assert client._cache_read(URL)["body"] == {"legacy": False}


def test_the_gzip_wins_over_a_plain_copy(settings, fake_sec):
    client = SecClient(settings, http=fake_sec.client(), sleep=lambda s: None)
    client._cache_write(URL, {"body": "new"})
    legacy = client._legacy_cache_path(URL)
    legacy.write_text(json.dumps({"body": "old"}), "utf-8")
    assert client._cache_read(URL) == {"body": "new"}


def test_the_conversion_keeps_every_byte_and_a_newer_gzip(tmp_path):
    import importlib.util
    from pathlib import Path

    path = Path(__file__).parents[2] / "scripts" / "gzip_sec_cache.py"
    spec = importlib.util.spec_from_file_location("gzip_sec_cache", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    plain = tmp_path / ("a" * 64 + ".json")
    raw = json.dumps({"body": "é" * 3000}).encode()
    plain.write_bytes(raw)
    assert mod.convert_one(plain) == "converted"
    assert not plain.exists()
    with gzip.open(tmp_path / ("a" * 64 + ".json.gz"), "rb") as fh:
        assert fh.read() == raw
    older = tmp_path / ("b" * 64 + ".json")
    older.write_text(json.dumps({"body": "old"}))
    with gzip.open(tmp_path / ("b" * 64 + ".json.gz"), "wt", encoding="utf-8") as fh:
        json.dump({"body": "new"}, fh)
    assert mod.convert_one(older) == "kept_newer_gzip"
    with gzip.open(tmp_path / ("b" * 64 + ".json.gz"), "rt", encoding="utf-8") as fh:
        assert json.load(fh) == {"body": "new"}


def test_a_document_read_without_store_is_not_cached(settings, fake_sec):
    client = SecClient(settings, http=fake_sec.client(), sleep=lambda s: None)
    client.get_text(URL, store=False)
    assert not client._cache_path(URL).exists() and not client._legacy_cache_path(URL).exists()
