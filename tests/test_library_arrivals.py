from pathlib import Path

from tankarr.database import Database
from tankarr.series_units import build_series_units
from tests.test_series_units import chapter, manga


def catalog(tmp_path):
    db = Database(tmp_path / "tankarr.sqlite3")
    db.initialize()
    db.upsert_manga({**manga(), "authors": []}, "en", "all")
    db.upsert_chapters("series", [chapter(1), chapter(2), chapter(3, language="it")])
    return db


def test_only_library_arrivals_change_the_order(tmp_path, monkeypatch):
    db = catalog(tmp_path)
    assert db.list_manga()[0]["last_library_update"] is None
    first = "2026-03-01T10:00:00+00:00"
    second = "2026-03-02T10:00:00+00:00"
    monkeypatch.setattr("tankarr.database.utc_now", lambda: first)
    db.mark_chapter_downloaded("chapter-1", Path("one.cbz"))
    monkeypatch.setattr("tankarr.database.utc_now", lambda: second)
    db.mark_chapter_downloaded("chapter-3", Path("it.cbz"))
    db.upsert_chapters("series", [chapter(1, title="Updated title")])
    db.mark_chapter_downloaded("chapter-1", Path("renamed.cbz"))
    assert db.get_chapter("chapter-1")["library_added_at"] == first
    assert db.list_manga()[0]["last_library_update"] == first
    db.mark_chapter_downloaded("chapter-2", Path("two.cbz"))
    assert db.get_manga("series")["last_library_update"] == second
    db.forget_duplicate_download("chapter-2")
    assert db.get_chapter("chapter-2")["library_added_at"] is None
    assert db.list_manga()[0]["last_library_update"] == first
    db.mark_chapter_downloaded("chapter-2", Path("again.cbz"))
    assert db.get_chapter("chapter-2")["library_added_at"] == second


def test_volume_files_carry_their_own_date(tmp_path):
    db = catalog(tmp_path)
    book = chapter(
        None, identifier="vol", volume="1", provider="manual", release_unit="volume"
    )
    saved = db.publish_external_chapter(
        "series", book, Path("volume.cbz"), "a" * 64, "b" * 64
    )
    assert saved["library_added_at"] == saved["first_seen_at"]
    assert not saved["library_added_estimated"]
    units = build_series_units(manga(), None, [saved], [], {})
    assert (
        units["books"][0]["files"][0]["library_added_at"] == saved["library_added_at"]
    )


def test_migration_uses_completed_jobs_or_import_records_and_never_catalogue_sync(
    tmp_path,
):
    db = catalog(tmp_path)
    db.mark_chapter_downloaded("chapter-1", Path("one.cbz"))
    db.mark_chapter_downloaded("chapter-2", Path("two.cbz"))
    db.publish_external_chapter(
        "series", chapter(4, provider="manual"), Path("four.cbz"), "a" * 64, "b" * 64
    )
    when = "2026-01-02T03:04:05+00:00"
    with db.connect() as conn:
        conn.execute("PRAGMA user_version=14")
        conn.execute(
            "UPDATE chapter_release SET library_added_at=NULL, updated_at='2026-10-12'"
        )
        conn.execute(
            """INSERT INTO download_job (manga_id,chapter_id,requested_language,status,created_at,updated_at)
            VALUES ('series','chapter-1','en','completed',?,?),('series','chapter-2','en','failed',?,?)""",
            (when,) * 4,
        )
    db.initialize(before_migration=lambda: None)
    assert db.get_chapter("chapter-1")["library_added_at"] == when
    assert db.get_chapter("chapter-1")["library_added_estimated"]
    assert db.get_chapter("chapter-2")["library_added_at"] is None
    manual = db.get_chapter("chapter-4")
    assert manual["library_added_at"] == manual["first_seen_at"]
    with db.connect() as conn:
        conn.execute("DELETE FROM download_job")
    db.initialize()
    assert db.get_chapter("chapter-1")["library_added_at"] == when


def test_library_and_compact_series_expose_the_same_arrival(tmp_path):
    from fastapi.testclient import TestClient

    from tankarr.app import create_app
    from tankarr.config import Settings
    from tests.test_importer import provision_library_identity

    settings = Settings(
        data_dir=tmp_path,
        library_dir=tmp_path / "library",
        monitor_enabled=False,
        metadata_enabled=False,
    )
    provision_library_identity(settings)
    db = catalog(tmp_path)
    assert db.path == settings.database_path
    db.mark_chapter_downloaded("chapter-1", settings.library_dir / "one.cbz")
    when = db.get_chapter("chapter-1")["library_added_at"]
    with TestClient(create_app(settings)) as client:
        library = client.get("/api/manga?fresh=true").json()
        assert library[0]["last_library_update"] == when
        releases = client.get("/api/manga/series/chapters").json()
        assert (
            next(row for row in releases if row["downloaded"])["library_added_at"]
            == when
        )
        compact = client.get("/api/manga/series?compact=true&fresh=true").json()
        slots = compact["chapter_index"]["slots"]
        files = [r for s in slots for r in s["releases"] if r["downloaded"]]
        assert files and all(r["library_added_at"] == when for r in files)
