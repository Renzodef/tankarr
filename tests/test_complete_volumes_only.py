"""Complete volumes only: no acquisition path may queue a chapter.

The guard lives in the database job gates, so the add-time backlog, source
refresh, Wanted searches, slot searches, failover, retries, recovery and
indexer grabs all meet the same refusal.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from tankarr.config import Settings
from tankarr.database import Database
from tankarr.monitor import ReleaseMonitor
from tankarr.volume_policy import (
    POLICY_NAME,
    VolumesOnlyRefusal,
    indexer_release_refusal,
    source_release_refusal,
)
from tests.test_continuing_acquisition import book, chapter, prepare
from tests.test_monitor import FakeService, FakeTorrents, RecordingWorker
from tests.test_queue_management import build_service, seed_manga


def source_book(number: int) -> dict:
    """A whole book a source lists as "Volume N", with no chapter number."""

    return {
        **chapter(number),
        "id": f"source-book-{number}",
        "chapter": None,
        "volume": str(number),
        "title": f"Volume {number}",
        "pages": 200,
    }


def indexer_release(**overrides) -> dict:
    return {
        "id": "release-1",
        "provider": "prowlarr",
        "info_hash": "0123456789abcdef0123456789abcdef01234567",
        "title": "Example v01 (Digital)",
        "category": "books",
        "language": "en",
        "size_bytes": 120 * 1024 * 1024,
        "source_url": "https://indexer.example.test/release-1",
        "volume": "1",
        **overrides,
    }


def strict_database(tmp_path: Path, status: str = "ended") -> Database:
    database = prepare(tmp_path, status)
    database.enforce_complete_volumes = True
    return database


# The guard itself


@pytest.mark.parametrize(
    ("release", "accepted"),
    [
        ({"release_unit": "volume", "volume": "1", "chapter": None}, True),
        ({"release_unit": "chapter", "volume": "2", "chapter": None}, True),
        ({"release_unit": "chapter", "volume": "1", "chapter": "3"}, False),
        ({"release_unit": "chapter", "volume": None, "chapter": "3"}, False),
        # An unmapped provider chapter keeps its volume tag: still a chapter.
        ({"volume": "1", "chapter": None, "source_chapter": "3"}, False),
    ],
)
def test_source_guard_accepts_whole_books_only(release, accepted):
    refusal = source_release_refusal(
        {**release, "language": "en"}, series_language="en"
    )
    assert (refusal is None) is accepted
    if not accepted:
        assert refusal.startswith(POLICY_NAME)


def test_source_guard_never_falls_back_to_another_language():
    refusal = source_release_refusal(
        {"release_unit": "volume", "volume": "1", "language": "fr"},
        series_language="en",
    )
    assert refusal and "no other language" in refusal


@pytest.mark.parametrize(
    ("overrides", "accepted"),
    [
        ({}, True),
        ({"title": "Example v01-05 (Digital)", "volume": "1-5"}, True),
        (
            {
                "title": "Example c012 (Digital)",
                "volume": None,
                "size_bytes": 9_000_000,
            },
            False,
        ),
        ({"title": "Example v02 c012", "volume": "2"}, False),
        ({"chapter": "12"}, False),
        ({"title": "Example v01 [French]"}, False),
        ({"title": "Example Deluxe Edition v01"}, False),
        ({"language": "ja"}, False),
        ({"title": "Example", "volume": None, "size_bytes": 0}, False),
    ],
)
def test_indexer_guard_accepts_volumes_and_identified_packs_only(overrides, accepted):
    refusal = indexer_release_refusal(
        indexer_release(**overrides), series_language="en"
    )
    assert (refusal is None) is accepted, refusal


# Database gates: every path that creates or restarts a job


def test_policy_is_off_by_default_and_existing_behaviour_is_kept(tmp_path: Path):
    database = prepare(tmp_path, "ended")
    database.upsert_chapters("manga-1", [chapter(1)])
    assert Settings().enforce_complete_volumes is False
    assert database.enforce_complete_volumes is False
    assert database.create_job("manga-1", "chapter-1", "en")["status"] == "queued"


def test_create_job_refuses_chapters_and_accepts_books(tmp_path: Path):
    database = strict_database(tmp_path)
    database.upsert_chapters("manga-1", [chapter(1), book(1), source_book(2)])
    database.set_release_book("book-1", "1")

    with pytest.raises(VolumesOnlyRefusal, match=POLICY_NAME):
        database.create_job("manga-1", "chapter-1", "en", origin="manual")
    with pytest.raises(VolumesOnlyRefusal):
        database.create_job("manga-1", "chapter-1", "en", force=True)

    assert database.create_job("manga-1", "book-1", "en")["status"] == "queued"
    assert database.create_job("manga-1", "source-book-2", "en")["status"] == "queued"


def test_queued_chapter_job_never_starts_once_the_policy_is_on(tmp_path: Path):
    database = prepare(tmp_path, "ended")
    database.upsert_chapters("manga-1", [chapter(1)])
    job = database.create_job("manga-1", "chapter-1", "en")

    database.enforce_complete_volumes = True
    assert database.claim_queued_job(job["id"], tmp_path / "planned.cbz") is None
    with pytest.raises(KeyError):
        database.get_job(job["id"])


def test_chapter_job_recovered_after_restart_never_starts(tmp_path: Path):
    database = prepare(tmp_path, "ended")
    database.upsert_chapters("manga-1", [chapter(1)])
    job = database.create_job("manga-1", "chapter-1", "en")
    database.update_job(job["id"], status="downloading")
    database.initialize()  # a restart puts interrupted jobs back in the queue
    assert database.get_job(job["id"])["status"] == "queued"

    database.enforce_complete_volumes = True
    assert database.claim_queued_job(job["id"], tmp_path / "planned.cbz") is None


def test_history_retry_of_a_chapter_is_refused(tmp_path: Path):
    database = prepare(tmp_path, "ended")
    database.upsert_chapters("manga-1", [chapter(1), book(1)])
    database.set_release_book("book-1", "1")
    chapter_job = database.create_job("manga-1", "chapter-1", "en")
    book_job = database.create_job("manga-1", "book-1", "en")
    for job in (chapter_job, book_job):
        database.update_job(job["id"], status="failed", message="HTTP 502")

    database.enforce_complete_volumes = True
    with pytest.raises(VolumesOnlyRefusal):
        database.retry_job(chapter_job["id"])
    assert database.get_job(chapter_job["id"])["status"] == "failed"
    assert database.retry_job(book_job["id"])["status"] == "queued"


def test_indexer_grabs_accept_volumes_and_packs_only(tmp_path: Path):
    database = strict_database(tmp_path)

    with pytest.raises(VolumesOnlyRefusal):
        database.create_torrent_download(
            "manga-1",
            indexer_release(title="Example c012", volume=None, size_bytes=9_000_000),
        )
    with pytest.raises(VolumesOnlyRefusal):
        database.create_torrent_download(
            "manga-1", indexer_release(language="fr", title="Example T01")
        )
    assert database.create_torrent_download("manga-1", indexer_release())["id"]
    pack = database.create_torrent_download(
        "manga-1",
        indexer_release(
            id="release-2",
            info_hash="1" * 40,
            title="Example v01-05 (Digital)",
            volume="1-5",
        ),
    )
    assert pack["id"]


def test_retry_of_a_chapter_torrent_is_refused(tmp_path: Path):
    database = prepare(tmp_path, "ended")
    download = database.create_torrent_download(
        "manga-1",
        indexer_release(title="Example c012", volume=None, size_bytes=9_000_000),
    )
    database.update_torrent_download(download["id"], status="failed")

    database.enforce_complete_volumes = True
    with pytest.raises(VolumesOnlyRefusal):
        database.retry_torrent_download(download["id"])


# Selection: add-time search, source refresh and Wanted


def test_selector_offers_books_only_and_says_why(tmp_path: Path):
    # A continuing series with an operator map falls back to chapters for
    # its missing books; the policy takes every one of them out.
    database = strict_database(tmp_path, status="ongoing")
    database.upsert_chapters("manga-1", [book(1), *(chapter(n) for n in range(1, 6))])
    database.set_release_book("book-1", "1")

    candidates = database.preferred_download_candidates("manga-1")
    assert {row["id"] for row in candidates} == {"book-1"}
    assert database.chapter_recovery_candidates("manga-1") == []

    explain: dict[str, list[str]] = {}
    database.preferred_missing_releases("manga-1", explain=explain)
    assert any(POLICY_NAME in reason for reason in explain["chapter-3"])


def test_chapter_mapping_does_not_reopen_chapters(tmp_path: Path):
    # Without the policy the operator map lets chapters fill missing books.
    database = prepare(tmp_path, "ongoing")
    database.upsert_chapters("manga-1", [chapter(n) for n in range(1, 6)])
    assert database.preferred_download_candidates("manga-1")

    database.enforce_complete_volumes = True
    assert database.preferred_download_candidates("manga-1") == []


@pytest.mark.asyncio
async def test_backlog_queues_books_and_leaves_missing_volumes_wanted(tmp_path: Path):
    # create_missing_download_jobs is the add-time search, the source refresh
    # and the Wanted search (all through ReleaseMonitor.queue_missing).
    database = Database(tmp_path / "tankarr.sqlite3")
    database.initialize()
    seed_manga(database)
    database.enforce_complete_volumes = True
    database.upsert_chapters(
        "manga-1",
        [
            {**source_book(2), "provider": "mangadex"},
            {**chapter(3), "volume": "3"},
            {**chapter(4), "volume": "3"},
        ],
    )
    service = build_service(tmp_path, database)

    jobs = await service.create_missing_download_jobs("manga-1")
    assert [job["chapter_id"] for job in jobs] == ["source-book-2"]
    # The single-chapter release seeded with the series is refused too.
    assert all(
        job["chapter_id"].startswith("source-book")
        for job in database.list_jobs(limit=50)
    )
    assert await service.create_missing_download_jobs("manga-1") == []
    # Nothing complete is offered for the rest: it stays Wanted.
    wanted = service.list_wanted()
    assert wanted and wanted[0]["manga"]["id"] == "manga-1"
    assert any(not slot.get("queue_status") for slot in wanted[0]["chapters"])


@pytest.mark.asyncio
async def test_manual_download_of_a_chapter_is_refused(tmp_path: Path):
    database = Database(tmp_path / "tankarr.sqlite3")
    database.initialize()
    seed_manga(database)
    database.enforce_complete_volumes = True
    service = build_service(tmp_path, database)

    with pytest.raises(VolumesOnlyRefusal):
        await service.create_manual_download_job("chapter-1")
    assert database.list_jobs(limit=10) == []


@pytest.mark.asyncio
async def test_failover_never_moves_to_a_chapter(tmp_path: Path):
    database = Database(tmp_path / "tankarr.sqlite3")
    database.initialize()
    seed_manga(database)
    database.upsert_chapters(
        "manga-1",
        [{**chapter(1), "id": "chapter-1-alt", "volume": "1", "provider": "mangapill"}],
    )
    service = build_service(tmp_path, database)
    job = database.create_job("manga-1", "chapter-1", "en")
    database.update_job(job["id"], status="failed", message="HTTP 502 from provider")

    database.enforce_complete_volumes = True
    assert await service.failover_failed_release(job["id"]) == []


def test_chapter_recovery_is_refused_with_the_reason(tmp_path: Path):
    from tankarr.chapter_recovery import ChapterRecovery

    database = strict_database(tmp_path)
    service = build_service(tmp_path, database)
    recovery = ChapterRecovery(service, RecordingWorker())
    with pytest.raises(VolumesOnlyRefusal, match="missing volumes stay Wanted"):
        recovery.preview("manga-1")


@pytest.mark.asyncio
async def test_wanted_indexer_search_skips_the_chapter_rung(tmp_path, monkeypatch):
    import tankarr.volume_hunt as volume_hunt

    database = strict_database(tmp_path, status="hiatus")
    settings = Settings(data_dir=tmp_path / "data", library_dir=tmp_path / "library")
    monitor = ReleaseMonitor(
        settings, database, FakeService(database, []), RecordingWorker()
    )
    monitor.torrents = FakeTorrents()
    monitor.torrents.search = AsyncMock(return_value={"results": []})
    hunt = AsyncMock(
        return_value={"grabbed": [], "errors": [], "searched_volumes": [2]}
    )
    monkeypatch.setattr(volume_hunt, "hunt_volumes", hunt)

    manga = database.get_manga("manga-1")
    row = {**chapter(3), "expected": True, "provider": "expected"}
    await monitor._recover_one_chapter(manga, row)

    monitor.torrents.search.assert_not_awaited()
    hunt.assert_awaited()
    channels = {
        attempt["channel"]
        for attempt in database.wanted_attempts("manga-1")["chapter:3"]
    }
    assert channels == {"indexer_book"}


# Add series: the unit is saved before any background search


@pytest.mark.asyncio
async def test_add_series_saves_the_volume_choice_before_returning(tmp_path: Path):
    from tankarr.komga import KomgaClient
    from tankarr.service import TankarrService

    class Provider:
        async def get_manga(self, manga_id: str) -> dict:
            return {
                "id": manga_id,
                "provider": "fixture",
                "title": "Example",
                "description": "",
                "cover_url": None,
                "authors": [],
                "status": "completed",
                "available_languages": ["en"],
                "source_url": "https://example.test/series",
            }

        async def list_chapters(self, manga_id: str, language: str) -> list[dict]:
            return [{**chapter(1), "provider": "fixture"}]

    database = Database(tmp_path / "tankarr.sqlite3")
    database.initialize()
    settings = Settings(data_dir=tmp_path / "data", library_dir=tmp_path / "library")
    service = TankarrService(settings, database, object(), KomgaClient(settings))
    service.provider_for = lambda name=None: Provider()  # type: ignore[method-assign]
    service._future_monitoring_capability = lambda manga, chapters: (True, "")  # type: ignore[method-assign]

    added = await service.add_manga(
        "series-1", "en", "all", "fixture", series_unit="volumes"
    )
    assert added["series_unit_override"] == "volumes"


# The API: settings, series page, slot search and manual download


def test_api_applies_the_policy_and_states_it(tmp_path: Path):
    from fastapi.testclient import TestClient

    from tankarr.app import create_app
    from tests.test_app_e2e import provision_library_identity

    settings = Settings(
        data_dir=tmp_path / "data",
        library_dir=tmp_path / "library",
        monitor_enabled=False,
        metadata_enabled=False,
        auth_required=False,
    )
    provision_library_identity(settings)
    app = create_app(settings)
    database = app.state.database
    database.upsert_manga(
        {
            "id": "strict",
            "provider": "local",
            "title": "Strict",
            "description": "",
            "authors": [],
            "status": "ongoing",
            "available_languages": ["en"],
        },
        "en",
        "all",
    )
    database.upsert_chapters(
        "strict",
        [
            {
                "id": "strict-2",
                "provider": "local",
                "volume": "1",
                "chapter": "2",
                "title": "",
                "language": "en",
                "groups": [],
                "publish_at": None,
                "source_url": "https://example.test/2",
            }
        ],
    )
    app.state.worker.enqueue = AsyncMock()

    with TestClient(app) as client:
        assert client.get("/api/manga/strict").json()["complete_volumes_only"] is False
        saved = client.put("/api/settings", json={"enforce_complete_volumes": True})
        assert saved.status_code == 200
        assert database.enforce_complete_volumes is True
        assert client.get("/api/manga/strict").json()["complete_volumes_only"] is True

        slot = client.post(
            "/api/manga/strict/chapters/search/automatic",
            json={"chapter": "2", "volume": "1"},
        )
        manual = client.post("/api/chapters/strict-2/download", json={})
        volume = client.post(
            "/api/manga/strict/chapters/search/automatic",
            json={"chapter": None, "volume": "1"},
        )

    assert slot.status_code == 200
    assert slot.json()["state"] == "volumes_only"
    assert manual.status_code == 409
    assert POLICY_NAME in manual.json()["detail"]
    # The chapter tagged with volume 1 is no answer to the volume slot.
    assert volume.status_code == 200
    assert volume.json()["queued"] == 0
    assert "stays Wanted" in volume.json()["message"]
    assert database.list_jobs(limit=10) == []
    app.state.worker.enqueue.assert_not_awaited()
