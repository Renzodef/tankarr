"""Read-only libraries: an existing collection adopted in place.

The safety criteria are checked against the files themselves: path, bytes
(SHA-256), inode, size, modification time, permissions and format of every
entry under the root stay exactly as they were, and nothing is copied into
the managed library.
"""

from __future__ import annotations

import hashlib
import os
import stat
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tankarr.app import create_app
from tankarr.config import Settings
from tankarr.database import AdoptedFileProtected, Database
from tests.test_importer import (
    PNG,
    make_volume_zip,
    provision_library_identity,
    wait_until_ready,
)


def build_collection(root: Path) -> None:
    """A collection organised by someone else, with the usual mess in it."""

    make_volume_zip(root / "Example Saga" / "Example Saga v01.cbz")
    make_volume_zip(root / "Example Saga" / "Example Saga v02.zip", pages=4)
    (root / "Example Saga" / "notes.epub").write_bytes(b"PK\x03\x04not-a-comic")
    (root / "Example Saga" / "cover.jpg").write_bytes(PNG)
    empty = root / "Example Saga" / "Example Saga v09.cbz"
    with zipfile.ZipFile(empty, "w") as archive:
        archive.writestr("readme.txt", "no pages")
    pages = root / "Folder Tale" / "Vol 03"
    pages.mkdir(parents=True)
    for index in range(1, 4):
        (pages / f"{index:03d}.png").write_bytes(PNG)
    make_volume_zip(root / "Twin Titles" / "Twin Titles v01.cbz")
    make_volume_zip(root / "Twin Titles" / "Twin Titles v01 (alt scan).cbz")
    make_volume_zip(root / "Twin Titles" / "Twin Titles v02.cbz")
    make_volume_zip(root / "Loose" / "Loose c001.cbz")


def snapshot(root: Path) -> dict[str, tuple]:
    """Everything the safety criteria promise to keep, for every entry."""

    entries: dict[str, tuple] = {}
    for path in sorted([root, *root.rglob("*")]):
        info = path.lstat()
        relative = path.relative_to(root).as_posix()
        if stat.S_ISDIR(info.st_mode):
            entries[relative] = (
                "dir",
                info.st_ino,
                info.st_mtime_ns,
                stat.S_IMODE(info.st_mode),
                tuple(sorted(child.name for child in path.iterdir())),
            )
        else:
            data = path.read_bytes()
            entries[relative] = (
                "file",
                hashlib.sha256(data).hexdigest(),
                info.st_ino,
                info.st_size,
                info.st_mtime_ns,
                stat.S_IMODE(info.st_mode),
                data[:4],
            )
    return entries


def make_read_only(root: Path) -> None:
    for path in sorted(root.rglob("*"), key=lambda item: -len(item.parts)):
        path.chmod(0o555 if path.is_dir() else 0o444)
    root.chmod(0o555)


def make_writable(root: Path) -> None:
    root.chmod(0o755)
    for path in root.rglob("*"):
        path.chmod(0o755 if path.is_dir() else 0o644)


def managed_files(library: Path) -> set[str]:
    return {
        path.relative_to(library).as_posix()
        for path in library.rglob("*")
        if path.is_file() and path.name != ".tankarr-library-id"
    }


@pytest.fixture
def app_settings(tmp_path: Path) -> Settings:
    settings = Settings(
        data_dir=tmp_path / "data",
        library_dir=tmp_path / "library",
        monitor_enabled=False,
    )
    provision_library_identity(settings)
    return settings


def add_series(database: Database, manga_id: str, title: str, mode: str) -> None:
    database.upsert_manga(
        {
            "id": manga_id,
            "provider": "catalogue",
            "title": title,
            "description": "",
            "authors": [],
            "original_language": "ja",
        },
        "en",
        mode,
    )


def volume_release(manga_id: str, volume: int) -> dict:
    return {
        "id": f"{manga_id}-offer-{volume}",
        "chapter": None,
        "volume": str(volume),
        "release_unit": "volume",
        "title": f"Volume {volume}",
        "language": "en",
        "provider": "prowlarr",
        "groups": [],
        "publish_at": None,
        "source_url": f"https://indexer.example/{manga_id}/{volume}",
    }


def test_preview_reports_books_duplicates_unresolved_and_unsupported(
    tmp_path: Path, app_settings: Settings
):
    collection = tmp_path / "collection"
    build_collection(collection)
    with TestClient(create_app(app_settings)) as client:
        wait_until_ready(client)
        database: Database = client.app.state.database
        # Two editions of one work: the preview must not pick either.
        add_series(database, "twin-a", "Twin Titles", "none")
        add_series(database, "twin-b", "Twin Titles", "none")
        root = client.post(
            "/api/readonly-libraries", json={"path": str(collection)}
        ).json()
        assert root["available"] is True
        assert root["volumes"] == 0

        preview = client.get(f"/api/readonly-libraries/{root['id']}/scan").json()

    groups = {group["title"]: group for group in preview["groups"]}
    saga = groups["Example Saga"]
    assert saga["mapping"] == "new"
    assert [
        (book["volume"], book["status"], book["format"]) for book in saga["books"]
    ] == [
        ("1", "new", "zip"),
        ("2", "new", "zip"),
    ]
    folder = groups["Folder Tale"]
    assert [
        (book["volume"], book["kind"], book["format"]) for book in folder["books"]
    ] == [("3", "folder", "folder")]
    twins = groups["Twin Titles"]
    assert twins["mapping"] == "ambiguous"
    assert twins["suggested_manga_id"] is None
    assert {item["id"] for item in twins["candidates"]} == {"twin-a", "twin-b"}
    assert twins["duplicates"] == [
        {
            "volume": "1",
            "paths": [
                "Twin Titles/Twin Titles v01 (alt scan).cbz",
                "Twin Titles/Twin Titles v01.cbz",
            ],
            "reason": "Several files claim this volume; none is adopted until one remains",
        }
    ]
    assert [book["status"] for book in twins["books"]] == [
        "duplicate",
        "duplicate",
        "new",
    ]
    assert groups["Loose"]["books"] == []
    assert groups["Loose"]["unresolved"][0]["path"] == "Loose/Loose c001.cbz"
    unsupported = {item["path"]: item["reason"] for item in preview["unsupported"]}
    assert unsupported == {
        "Example Saga/Example Saga v09.cbz": "No pages found in this file",
        "Example Saga/notes.epub": "Unsupported format: .epub",
    }
    assert preview["summary"]["ambiguous"] == 1
    assert preview["summary"]["duplicates"] == 2
    assert preview["summary"]["unsupported"] == 2


def test_adoption_never_changes_a_read_only_root(
    tmp_path: Path, app_settings: Settings
):
    collection = tmp_path / "collection"
    build_collection(collection)
    make_read_only(collection)
    before = snapshot(collection)
    try:
        with TestClient(create_app(app_settings)) as client:
            wait_until_ready(client)
            library_before = managed_files(app_settings.library_dir)
            root = client.post(
                "/api/readonly-libraries",
                json={"path": str(collection), "label": "Shelf"},
            ).json()
            if os.geteuid() != 0:
                assert root["writable"] is False
            preview = client.get(f"/api/readonly-libraries/{root['id']}/scan").json()
            keys = {group["title"]: group["key"] for group in preview["groups"]}

            adopted = client.post(
                f"/api/readonly-libraries/{root['id']}/adopt",
                json={
                    "groups": [
                        {
                            "key": keys["Example Saga"],
                            "new_series": {"title": "Example Saga", "language": "en"},
                        },
                        {
                            "key": keys["Folder Tale"],
                            "new_series": {"title": "Folder Tale", "language": "en"},
                        },
                    ]
                },
            )
            assert adopted.status_code == 200, adopted.text
            result = adopted.json()
            assert result["registered"] == 3
            assert result["errors"] == []
            saga_id = next(
                item["manga_id"]
                for item in result["series"]
                if item["title"] == "Example Saga"
            )

            # The same request again registers nothing new.
            again = client.post(
                f"/api/readonly-libraries/{root['id']}/adopt",
                json={
                    "groups": [
                        {"key": keys["Example Saga"], "target_manga_id": saga_id},
                    ]
                },
            ).json()
            assert again["registered"] == 0
            assert again["unchanged"] == 2
            rescan = client.get(f"/api/readonly-libraries/{root['id']}/scan").json()
            saga = next(g for g in rescan["groups"] if g["title"] == "Example Saga")
            assert saga["mapping"] == "registered"
            assert {book["status"] for book in saga["books"]} == {"registered"}

            database: Database = client.app.state.database
            series = database.get_manga(saga_id)
            assert series["monitor_mode"] == "none"
            assert not series["monitored"]
            owned = [
                chapter
                for chapter in database.list_all_chapters(saga_id)
                if chapter["downloaded"]
            ]
            assert sorted(chapter["volume"] for chapter in owned) == ["1", "2"]
            assert all(chapter["library_path"] is None for chapter in owned)
            with database.connect() as connection:
                assert (
                    connection.execute("SELECT COUNT(*) FROM download_job").fetchone()[
                        0
                    ]
                    == 0
                )

            volumes = client.get(f"/api/manga/{saga_id}/adopted-volumes").json()[
                "volumes"
            ]
            assert [item["state"] for item in volumes] == ["available", "available"]
            assert volumes[0]["path"] == str(
                collection / "Example Saga" / "Example Saga v01.cbz"
            )

            # The managed-file actions refuse an adopted book instead of
            # deleting, replacing or reclaiming it.
            chapter_id = owned[0]["id"]
            refused = client.delete(f"/api/manga/{saga_id}/chapters/{chapter_id}/file")
            assert refused.status_code == 409
            assert "read-only library" in refused.json()["detail"]
            refused = client.delete(
                f"/api/manga/{saga_id}/volumes/1/files", params={"language": "en"}
            )
            assert refused.status_code == 409
            with pytest.raises(AdoptedFileProtected):
                database.mark_chapter_downloaded(
                    chapter_id, app_settings.library_dir / "x.cbz"
                )

            # Deleting the series with its files touches only the managed library.
            preview = client.get(f"/api/manga/{saga_id}/delete-preview").json()
            assert preview["files"] == 0
            deleted = client.delete(
                f"/api/manga/{saga_id}",
                params={
                    "delete_files": "true",
                    "background": "false",
                    "confirmation_snapshot": preview["snapshot"],
                },
            )
            assert deleted.status_code == 200, deleted.text

            removed = client.delete(f"/api/readonly-libraries/{root['id']}").json()
            assert removed["volumes_forgotten"] == 1
            assert client.get("/api/readonly-libraries").json()["roots"] == []
            assert managed_files(app_settings.library_dir) == library_before
        after = snapshot(collection)
    finally:
        make_writable(collection)
    assert after == before


def test_a_missing_root_keeps_its_books_owned_and_unavailable(
    tmp_path: Path, app_settings: Settings
):
    collection = tmp_path / "collection"
    make_volume_zip(collection / "Example Saga" / "Example Saga v01.cbz")
    with TestClient(create_app(app_settings)) as client:
        wait_until_ready(client)
        database: Database = client.app.state.database
        add_series(database, "saga", "Example Saga", "all")
        database.upsert_chapters("saga", [volume_release("saga", 1)])
        root = client.post(
            "/api/readonly-libraries", json={"path": str(collection)}
        ).json()
        preview = client.get(f"/api/readonly-libraries/{root['id']}/scan").json()
        group = preview["groups"][0]
        assert group["mapping"] == "matched"
        assert group["suggested_manga_id"] == "saga"
        client.post(
            f"/api/readonly-libraries/{root['id']}/adopt",
            json={"groups": [{"key": group["key"], "target_manga_id": "saga"}]},
        )
        assert database.preferred_missing_releases("saga") == []

        unmounted = tmp_path / "unmounted"
        collection.rename(unmounted)
        roots = client.get("/api/readonly-libraries").json()["roots"]
        assert roots[0]["available"] is False
        assert roots[0]["volumes"] == 1
        volumes = client.get(f"/api/readonly-libraries/{root['id']}/volumes").json()
        assert [item["state"] for item in volumes["volumes"]] == ["root_unavailable"]
        assert volumes["volumes"][0]["available"] is False
        assert (
            client.get(f"/api/readonly-libraries/{root['id']}/scan").status_code == 409
        )
        # Still owned: an unmounted share never becomes a download backlog.
        assert database.preferred_missing_releases("saga") == []
        assert [c["downloaded"] for c in database.list_all_chapters("saga")].count(
            True
        ) == 1

        unmounted.rename(collection)
        volumes = client.get(f"/api/readonly-libraries/{root['id']}/volumes").json()
        assert [item["state"] for item in volumes["volumes"]] == ["available"]

        # A file removed from a mounted root is reported, not forgotten.
        (collection / "Example Saga" / "Example Saga v01.cbz").unlink()
        preview = client.get(f"/api/readonly-libraries/{root['id']}/scan").json()
        assert preview["missing"] == [
            {
                "path": "Example Saga/Example Saga v01.cbz",
                "manga_id": "saga",
                "title": "Example Saga",
                "volume": "1",
            }
        ]
        volumes = client.get(f"/api/readonly-libraries/{root['id']}/volumes").json()
        assert [item["state"] for item in volumes["volumes"]] == ["missing"]


def test_mixed_series_wants_only_the_volumes_owned_nowhere(
    tmp_path: Path, app_settings: Settings
):
    collection = tmp_path / "collection"
    make_volume_zip(collection / "Example Saga" / "Example Saga v01.cbz")
    make_volume_zip(collection / "Example Saga" / "Example Saga v02.cbz")
    make_volume_zip(collection / "Example Saga" / "Example Saga v04.cbz")
    with TestClient(create_app(app_settings)) as client:
        wait_until_ready(client)
        database: Database = client.app.state.database
        add_series(database, "saga", "Example Saga", "all")
        database.upsert_chapters(
            "saga", [volume_release("saga", number) for number in range(1, 5)]
        )
        managed = app_settings.library_dir / "Example Saga" / "Example Saga - v004.cbz"
        make_volume_zip(managed)
        database.mark_chapter_downloaded("saga-offer-4", managed)
        wanted_before = {
            item["volume"] for item in database.preferred_missing_releases("saga")
        }
        assert wanted_before == {"1", "2", "3"}

        root = client.post(
            "/api/readonly-libraries", json={"path": str(collection)}
        ).json()
        preview = client.get(f"/api/readonly-libraries/{root['id']}/scan").json()
        group = preview["groups"][0]
        assert {book["volume"]: book["status"] for book in group["books"]} == {
            "1": "new",
            "2": "new",
            "4": "owned",
        }
        result = client.post(
            f"/api/readonly-libraries/{root['id']}/adopt",
            json={"groups": [{"key": group["key"], "target_manga_id": "saga"}]},
        ).json()
        assert result["registered"] == 2
        assert result["duplicates"] == [
            {
                "volume": "4",
                "paths": ["Example Saga/Example Saga v04.cbz"],
                "series": "Example Saga",
                "reason": "The series already owns this volume",
            }
        ]
        # Monitoring the existing series is unchanged by adoption.
        assert database.get_manga("saga")["monitor_mode"] == "all"
        wanted = database.preferred_missing_releases("saga")
        assert [item["volume"] for item in wanted] == ["3"]
        with database.connect() as connection:
            assert (
                connection.execute("SELECT COUNT(*) FROM download_job").fetchone()[0]
                == 0
            )
        # The managed book is still the managed one.
        assert database.get_chapter("saga-offer-4")["library_path"] == str(managed)


def test_roots_cannot_overlap_where_tankarr_writes(
    tmp_path: Path, app_settings: Settings
):
    collection = tmp_path / "collection"
    collection.mkdir()
    with TestClient(create_app(app_settings)) as client:
        wait_until_ready(client)
        for path in (
            app_settings.library_dir,
            app_settings.library_dir / "nested",
            app_settings.data_dir,
            tmp_path,
        ):
            path.mkdir(exist_ok=True)
            response = client.post("/api/readonly-libraries", json={"path": str(path)})
            assert response.status_code == 400, path
        assert (
            client.post("/api/readonly-libraries", json={"path": "relative/path"})
        ).status_code == 400
        assert (
            client.post(
                "/api/readonly-libraries", json={"path": str(collection)}
            ).status_code
            == 201
        )
        nested = collection / "inner"
        nested.mkdir()
        assert (
            client.post("/api/readonly-libraries", json={"path": str(nested)})
        ).status_code == 400
        # The managed-library guard refuses any path inside the root.
        service = client.app.state.service
        from tankarr.service import UnsafeLibraryPath

        with pytest.raises(UnsafeLibraryPath):
            service._confined_library_path(
                collection / "Example Saga v01.cbz", service._library_root()
            )
