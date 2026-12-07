"""Adopting torrents a person added to qBittorrent by hand (issue #181)."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tankarr.app import create_app
from tankarr.config import Settings
from tankarr.database import Database
from tankarr.torrents import TorrentManager
from tests.test_importer import provision_library_identity
from tests.test_torrents import (
    FakeMetadata,
    FakeProwlarr,
    FakeService,
    RemovableFakeQBitTorrent,
    SuccessfulImporter,
    release,
    seed,
)

MANUAL_HASH = "c" * 40
MANUAL_NAME = "The Legend of Kamui v03 (2026) (Digital)"


def _manager(tmp_path: Path):
    database = Database(tmp_path / "tankarr.sqlite3")
    database.initialize()
    seed(database)
    content = tmp_path / "download"
    content.mkdir(exist_ok=True)
    qbit = RemovableFakeQBitTorrent(content)
    service = FakeService(tmp_path)
    service.settings.torrent_completed_action = "seed"
    service.settings.torrent_orphan_grace_hours = 24
    manager = TorrentManager(
        database, service, SuccessfulImporter(), FakeMetadata(), FakeProwlarr(), qbit
    )
    return database, qbit, manager


def _manual_torrent(**overrides):
    return {
        "hash": MANUAL_HASH.upper(),
        "name": MANUAL_NAME,
        "category": "tankarr",
        "state": "uploading",
        "progress": 1,
        "total_size": 123456789,
        "added_on": int(time.time()) - 600,
        **overrides,
    }


@pytest.mark.asyncio
async def test_foreign_torrents_lists_only_what_tankarr_never_added(tmp_path: Path):
    database, qbit, manager = _manager(tmp_path)
    tracked = database.create_torrent_download("kamui", release())
    dropped = database.create_torrent_download(
        "kamui", {**release(info_hash="a" * 40), "id": "rel-a"}
    )
    database.delete_torrent_download(dropped["id"])
    qbit.category_torrents = [
        {"hash": tracked["info_hash"], "name": "tracked"},
        {"hash": "a" * 40, "name": "Tankarr leftover"},
        _manual_torrent(),
    ]

    found = await manager.foreign_torrents()

    assert [item["info_hash"] for item in found] == [MANUAL_HASH]
    assert found[0]["name"] == MANUAL_NAME
    assert found[0]["size_bytes"] == 123456789
    assert found[0]["volume_hint"] == "3"
    assert found[0]["chapter_hint"] is None


@pytest.mark.asyncio
async def test_adopted_torrent_becomes_a_job_and_imports_like_any_other(
    tmp_path: Path,
):
    database, qbit, manager = _manager(tmp_path)
    qbit.current = _manual_torrent()
    qbit.category_torrents = [_manual_torrent()]
    manager.last_orphan_sweep = {"foreign": 1, "foreign_names": [MANUAL_NAME]}

    job = await manager.adopt(MANUAL_HASH.upper(), "kamui")

    assert job["source"] == "qbittorrent"
    assert job["info_hash"] == MANUAL_HASH
    assert job["title"] == MANUAL_NAME
    assert job["volume_hint"] == "3"
    assert await manager.foreign_torrents() == []
    assert manager.last_orphan_sweep == {"foreign": 0, "foreign_names": []}

    assert await manager.poll_once() == {"checked": 1, "imported": 1}
    assert database.get_torrent_download(job["id"])["status"] == "imported"
    # Adopted, never added by Tankarr: nothing was handed to the client.
    assert qbit.added == []


@pytest.mark.asyncio
async def test_adoption_refuses_torrents_outside_the_category_or_unknown(
    tmp_path: Path,
):
    database, qbit, manager = _manager(tmp_path)

    with pytest.raises(ValueError, match="40-character"):
        await manager.adopt("not-a-hash", "kamui")
    with pytest.raises(ValueError, match="does not have"):
        await manager.adopt(MANUAL_HASH, "kamui")

    qbit.current = _manual_torrent(category="movies")
    with pytest.raises(ValueError, match="category"):
        await manager.adopt(MANUAL_HASH, "kamui")
    with pytest.raises(KeyError):
        await manager.adopt(MANUAL_HASH, "missing-series")

    qbit.current = _manual_torrent()
    await manager.adopt(MANUAL_HASH, "kamui")
    with pytest.raises(ValueError, match="already tracks"):
        await manager.adopt(MANUAL_HASH, "kamui")
    assert len(database.list_torrent_downloads(limit=10)) == 1


@pytest.mark.asyncio
async def test_adoption_requires_the_english_language_profile(tmp_path: Path):
    database, qbit, manager = _manager(tmp_path)
    database.update_manga("kamui", {"preferred_language": "it"})
    qbit.current = _manual_torrent()

    with pytest.raises(ValueError, match="English"):
        await manager.adopt(MANUAL_HASH, "kamui")


@pytest.mark.asyncio
async def test_retry_of_an_adopted_torrent_removed_from_the_client_explains_why(
    tmp_path: Path,
):
    database, qbit, manager = _manager(tmp_path)
    qbit.current = _manual_torrent(state="downloading", progress=0.5)
    job = await manager.adopt(MANUAL_HASH, "kamui")
    database.update_torrent_download(job["id"], status="failed")
    qbit.current = None

    with pytest.raises(ValueError, match="by hand"):
        await manager.retry(job["id"])


def test_foreign_torrent_api_without_qbittorrent(tmp_path: Path):
    settings = Settings(
        data_dir=tmp_path / "data",
        library_dir=tmp_path / "library",
        monitor_enabled=False,
        metadata_enabled=False,
        auth_required=False,
    )
    provision_library_identity(settings)
    database = Database(settings.database_path)
    database.initialize()
    seed(database)

    with TestClient(create_app(settings)) as client:
        listed = client.get("/api/torrents/foreign")
        adopted = client.post(
            f"/api/torrents/foreign/{MANUAL_HASH}/adopt", json={"manga_id": "kamui"}
        )

    assert listed.status_code == 200
    assert listed.json() == []
    assert adopted.status_code == 409
    assert "not configured" in adopted.json()["detail"]
