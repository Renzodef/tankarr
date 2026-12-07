"""Read-only libraries: adopt an existing collection in place.

An operator points Tankarr at a folder that already holds their books. Tankarr
scans it, shows what it found, and on an explicit mapping records each book as
owned by a series without copying, moving, renaming or repackaging anything.

Safety comes from the data model, not from care in every caller:

* An adopted book is a ``chapter_release`` row with provider ``adopted``,
  ``downloaded=1`` and no ``library_path``. Every managed-library operation
  (organize, delete, replace, recycle, reader sync) works from
  ``library_path`` or the managed naming scheme under the library root, so
  none of them can reach a file in a read-only library; the database refuses
  the deletion and replacement paths outright.
* The location lives in ``adopted_file`` and is only ever opened for reading
  here: directory listings, ``stat`` and archive indexes for the preview.
* A root must not overlap the managed library, the data folder or a download
  folder, the places where Tankarr does write and delete.

A root that is not mounted leaves every record in place; its books are shown
as unavailable and still count as owned, so a missing mount never turns into a
backlog of downloads.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import secrets
import stat
from pathlib import Path
from typing import Any

from tankarr.archive import IMAGE_SUFFIXES
from tankarr.chapter_mapping import canonical_number
from tankarr.config import Settings
from tankarr.database import ADOPTED_PROVIDER, Database, utc_now
from tankarr.importer import (
    ARCHIVE_SUFFIXES,
    MIN_FOLDER_IMAGES,
    PDF_SUFFIXES,
    RAR_SUFFIXES,
    LibraryImporter,
    _pdf_page_count,
    _rar_image_count,
    _zip_image_count,
    is_rar_file,
    natural_key,
)
from tankarr.service import LocalImportConflict

# Files a collection keeps next to its books. They are neither books nor
# something to report as unsupported.
SIDECAR_SUFFIXES = frozenset(
    {*IMAGE_SUFFIXES, ".xml", ".nfo", ".json", ".txt", ".md", ".opf", ".db"}
)


class ReadOnlyLibraryError(ValueError):
    """A request about a read-only library that cannot be carried out."""


def adopted_chapter_id(root_id: str, relative_path: str) -> str:
    digest = hashlib.sha256(f"{root_id}\0{relative_path}".encode()).hexdigest()
    return f"adopted-{digest[:32]}"


def _normalized_title(value: object) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", str(value or "").casefold()).split())


def _within(path: Path, other: Path) -> bool:
    return path == other or other in path.parents


class ReadOnlyLibraries:
    def __init__(self, settings: Settings, database: Database, service: Any):
        self.settings = settings
        self.database = database
        self.service = service

    # ------------------------------- roots ---------------------------------

    def get_root(self, root_id: str) -> dict[str, Any]:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM readonly_library_root WHERE id=?", (root_id,)
            ).fetchone()
        if row is None:
            raise KeyError(root_id)
        return dict(row)

    @staticmethod
    def _root_available(path: Path) -> bool:
        try:
            return path.is_dir() and not path.is_symlink()
        except OSError:
            return False

    def list_roots(self) -> list[dict[str, Any]]:
        with self.database.connect() as connection:
            roots = [
                dict(row)
                for row in connection.execute(
                    "SELECT * FROM readonly_library_root ORDER BY lower(label), path"
                )
            ]
            counts = {
                str(row["root_id"]): int(row["count"])
                for row in connection.execute(
                    "SELECT root_id, COUNT(*) AS count FROM adopted_file GROUP BY root_id"
                )
            }
        result = []
        for root in roots:
            path = Path(root["path"])
            available = self._root_available(path)
            result.append(
                {
                    **root,
                    "available": available,
                    # Informational only: Tankarr never writes here either way.
                    "writable": available and os.access(path, os.W_OK),
                    "volumes": counts.get(str(root["id"]), 0),
                }
            )
        return result

    def _forbidden_roots(self) -> list[tuple[str, Path]]:
        candidates: list[tuple[str, Path | None]] = [
            ("the managed library", self.settings.library_dir),
            ("the data folder", self.settings.data_dir),
            ("the torrent download folder", self.settings.torrent_download_dir),
            ("the Usenet download folder", self.settings.usenet_download_dir),
        ]
        resolved: list[tuple[str, Path]] = []
        for label, path in candidates:
            if path is None:
                continue
            try:
                resolved.append((label, Path(path).resolve()))
            except OSError:
                continue
        return resolved

    def add_root(self, raw_path: str, label: str = "") -> dict[str, Any]:
        self.service.assert_mutations_allowed(db_only=True)
        text = str(raw_path or "").strip()
        if not text:
            raise ReadOnlyLibraryError("Enter the folder of the existing library")
        path = Path(text)
        if not path.is_absolute():
            raise ReadOnlyLibraryError("The folder must be an absolute path")
        if path.is_symlink():
            raise ReadOnlyLibraryError("The folder must not be a symbolic link")
        if not path.is_dir():
            raise ReadOnlyLibraryError(f"Folder not found: {path}")
        resolved = path.resolve()
        if resolved == Path(resolved.anchor):
            raise ReadOnlyLibraryError("The root of the file system cannot be adopted")
        for name, forbidden in self._forbidden_roots():
            if _within(resolved, forbidden) or _within(forbidden, resolved):
                raise ReadOnlyLibraryError(
                    f"A read-only library cannot overlap {name} ({forbidden}), "
                    "where Tankarr writes and deletes files"
                )
        for existing in self.list_roots():
            other = Path(existing["path"])
            if _within(resolved, other) or _within(other, resolved):
                raise ReadOnlyLibraryError(
                    f"This folder overlaps the read-only library {other}"
                )
        root = {
            "id": secrets.token_hex(8),
            "path": str(resolved),
            "label": " ".join(str(label or "").split())[:120] or resolved.name,
            "created_at": utc_now(),
        }
        with self.database.connect() as connection:
            connection.execute(
                "INSERT INTO readonly_library_root (id, path, label, created_at) "
                "VALUES (:id, :path, :label, :created_at)",
                root,
            )
        return next(item for item in self.list_roots() if item["id"] == root["id"])

    def remove_root(self, root_id: str) -> dict[str, Any]:
        """Forget a root and the books adopted from it. Its files are not touched."""

        self.service.assert_mutations_allowed(db_only=True)
        self.get_root(root_id)
        with self.database.connect() as connection:
            forgotten = connection.execute(
                "DELETE FROM chapter_release WHERE provider=? AND id IN "
                "(SELECT chapter_id FROM adopted_file WHERE root_id=?)",
                (ADOPTED_PROVIDER, root_id),
            ).rowcount
            connection.execute("DELETE FROM adopted_file WHERE root_id=?", (root_id,))
            connection.execute(
                "DELETE FROM readonly_library_root WHERE id=?", (root_id,)
            )
        return {"removed": root_id, "volumes_forgotten": int(forgotten)}

    # ------------------------------ scanning --------------------------------

    def _walk(
        self,
        directory: Path,
        root: Path,
        items: list[dict[str, Any]],
        unsupported: list[dict[str, str]],
    ) -> None:
        try:
            children = sorted(directory.iterdir(), key=lambda p: natural_key(p.name))
        except OSError as exc:
            unsupported.append(
                {
                    "path": directory.relative_to(root).as_posix() or ".",
                    "reason": f"Folder cannot be read: {exc.strerror or exc}",
                }
            )
            return
        for child in children:
            if child.name.startswith("."):
                continue
            relative = child.relative_to(root).as_posix()
            if child.is_symlink():
                unsupported.append(
                    {"path": relative, "reason": "Symbolic links are not followed"}
                )
                continue
            if child.is_dir():
                try:
                    direct_images = [
                        entry
                        for entry in child.iterdir()
                        if entry.is_file()
                        and not entry.is_symlink()
                        and entry.suffix.lower() in IMAGE_SUFFIXES
                    ]
                except OSError:
                    direct_images = []
                if len(direct_images) >= MIN_FOLDER_IMAGES:
                    item = LibraryImporter._folder_item(
                        child, relative, len(direct_images)
                    )
                    item["format"] = "folder"
                    items.append(item)
                else:
                    self._walk(child, root, items, unsupported)
                continue
            if not child.is_file():
                unsupported.append({"path": relative, "reason": "Not a regular file"})
                continue
            suffix = child.suffix.lower()
            if suffix not in ARCHIVE_SUFFIXES:
                if suffix not in SIDECAR_SUFFIXES:
                    unsupported.append(
                        {
                            "path": relative,
                            "reason": f"Unsupported format: {suffix or 'no extension'}",
                        }
                    )
                continue
            if suffix in PDF_SUFFIXES:
                images = _pdf_page_count(child)
                if images == -1:
                    unsupported.append(
                        {
                            "path": relative,
                            "reason": "Reading PDFs requires the pdfinfo tool",
                        }
                    )
                    continue
                file_format = "pdf"
            elif suffix in RAR_SUFFIXES or is_rar_file(child):
                images = _rar_image_count(child)
                if images == -1:
                    unsupported.append(
                        {
                            "path": relative,
                            "reason": "Reading RAR archives requires bsdtar, unar, unrar or 7-Zip",
                        }
                    )
                    continue
                file_format = "rar"
            else:
                images = _zip_image_count(child)
                file_format = "zip"
            if images <= 0:
                unsupported.append(
                    {"path": relative, "reason": "No pages found in this file"}
                )
                continue
            item = LibraryImporter._archive_item(child, relative, images)
            item["format"] = file_format
            items.append(item)

    def _adopted_rows(self, root_id: str) -> dict[str, dict[str, Any]]:
        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT a.*, c.manga_id, c.volume, c.language
                FROM adopted_file a
                JOIN chapter_release c ON c.id = a.chapter_id
                WHERE a.root_id=?
                """,
                (root_id,),
            ).fetchall()
        return {str(row["relative_path"]): dict(row) for row in rows}

    def _series_index(self) -> list[dict[str, Any]]:
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT id, title, metadata_title, title_override, preferred_language "
                "FROM manga"
            ).fetchall()
        series = []
        for row in rows:
            names = {
                _normalized_title(row[key])
                for key in ("title", "metadata_title", "title_override")
                if row[key]
            }
            series.append(
                {
                    "id": str(row["id"]),
                    "title": str(
                        row["title_override"] or row["metadata_title"] or row["title"]
                    ),
                    "language": str(row["preferred_language"] or ""),
                    "names": names,
                }
            )
        return series

    def _owned_volumes(
        self, manga_id: str, *, exclude_ids: set[str] = frozenset()
    ) -> dict[str, str]:
        """Volumes a series already owns in its language, with the owning release."""

        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT c.id, c.volume, c.chapter, c.canonical_chapter, c.release_unit
                FROM chapter_release c
                JOIN manga m ON m.id = c.manga_id
                WHERE c.manga_id=? AND c.downloaded=1
                  AND c.language = m.preferred_language
                """,
                (manga_id,),
            ).fetchall()
        owned: dict[str, str] = {}
        for row in rows:
            if str(row["id"]) in exclude_ids:
                continue
            chapter = (
                None
                if str(row["release_unit"] or "chapter") == "volume"
                else canonical_number(row["canonical_chapter"] or row["chapter"])
            )
            volume = canonical_number(row["volume"])
            if volume is not None and chapter is None:
                owned.setdefault(volume, str(row["id"]))
        return owned

    @staticmethod
    def _changed(record: dict[str, Any], current: os.stat_result) -> bool:
        return (
            int(record["size"]) != _entry_size(current)
            or int(record["mtime_ns"]) != current.st_mtime_ns
            or (
                record.get("inode") is not None
                and int(record["inode"]) != current.st_ino
            )
        )

    def _scan_groups(self, root: Path) -> tuple[list[dict[str, Any]], list[dict]]:
        items: list[dict[str, Any]] = []
        unsupported: list[dict[str, str]] = []
        self._walk(root, root, items, unsupported)
        formats = {item["path"]: item.pop("format") for item in items}
        groups = LibraryImporter._group_items(items, root=root)
        for group in groups:
            for item in group["items"]:
                item["format"] = formats[item["path"]]
        return groups, unsupported

    def _resolved_root(self, root_id: str) -> tuple[dict[str, Any], Path]:
        record = self.get_root(root_id)
        root = Path(record["path"])
        if not self._root_available(root):
            raise FileNotFoundError(
                f"The read-only library {record['label']} is not available at "
                f"{root}; its books stay recorded and are shown as unavailable"
            )
        return record, root

    def _classify(
        self,
        root: Path,
        group: dict[str, Any],
        adopted: dict[str, dict[str, Any]],
        target_id: str | None,
    ) -> dict[str, Any]:
        """Sort one group's files into books, duplicates and unresolved files."""

        books: list[dict[str, Any]] = []
        unresolved: list[dict[str, str]] = []
        for item in group["items"]:
            if item.get("chapter"):
                unresolved.append(
                    {
                        "path": item["path"],
                        "reason": "Loose chapters are not adopted; only numbered volumes are",
                    }
                )
                continue
            volume = canonical_number(item.get("volume"))
            if volume is None:
                unresolved.append(
                    {
                        "path": item["path"],
                        "reason": "No volume number could be read from the name",
                    }
                )
                continue
            books.append({**item, "volume": volume})
        by_volume: dict[str, list[dict[str, Any]]] = {}
        for book in books:
            by_volume.setdefault(book["volume"], []).append(book)
        own_ids = {
            adopted[book["path"]]["chapter_id"]
            for book in books
            if book["path"] in adopted
        }
        owned = self._owned_volumes(target_id, exclude_ids=own_ids) if target_id else {}
        duplicates: list[dict[str, Any]] = []
        for volume, members in by_volume.items():
            if len(members) > 1:
                duplicates.append(
                    {
                        "volume": volume,
                        "paths": [member["path"] for member in members],
                        "reason": "Several files claim this volume; none is adopted until one remains",
                    }
                )
        duplicate_volumes = {entry["volume"] for entry in duplicates}
        for book in books:
            record = adopted.get(book["path"])
            if record is not None:
                try:
                    current = (root / book["path"]).stat()
                except OSError:
                    current = None
                if target_id and str(record["manga_id"]) != target_id:
                    book["status"] = "conflict"
                    book["reason"] = "Already adopted by another series"
                elif current is not None and self._changed(record, current):
                    book["status"] = "changed"
                else:
                    book["status"] = "registered"
                book["manga_id"] = str(record["manga_id"])
            elif book["volume"] in duplicate_volumes:
                book["status"] = "duplicate"
            elif book["volume"] in owned:
                book["status"] = "owned"
                book["reason"] = "The series already owns this volume"
            else:
                book["status"] = "new"
        books.sort(
            key=lambda book: (_number_key(book["volume"]), natural_key(book["path"]))
        )
        return {"books": books, "duplicates": duplicates, "unresolved": unresolved}

    def scan(self, root_id: str) -> dict[str, Any]:
        """Preview what adopting this root would register. Nothing is written."""

        record, root = self._resolved_root(root_id)
        groups, unsupported = self._scan_groups(root)
        adopted = self._adopted_rows(root_id)
        series = self._series_index()
        titles = {item["id"]: item["title"] for item in series}
        seen: set[str] = set()
        preview_groups = []
        for group in groups:
            seen.update(item["path"] for item in group["items"])
            registered = sorted(
                {
                    str(adopted[item["path"]]["manga_id"])
                    for item in group["items"]
                    if item["path"] in adopted
                }
            )
            wanted_name = _normalized_title(group["title"])
            candidates = [
                {"id": item["id"], "title": item["title"], "language": item["language"]}
                for item in series
                if wanted_name and wanted_name in item["names"]
            ]
            if len(registered) == 1:
                mapping, suggested = "registered", registered[0]
            elif len(registered) > 1:
                mapping, suggested = "ambiguous", None
            elif len(candidates) == 1:
                mapping, suggested = "matched", candidates[0]["id"]
            elif candidates:
                mapping, suggested = "ambiguous", None
            else:
                mapping, suggested = "new", None
            classified = self._classify(root, group, adopted, suggested)
            preview_groups.append(
                {
                    "key": group["key"],
                    "title": group["title"],
                    "authors": group["authors"],
                    "mapping": mapping,
                    "suggested_manga_id": suggested,
                    "suggested_title": titles.get(suggested or ""),
                    "candidates": candidates,
                    **classified,
                }
            )
        missing = [
            {
                "path": path,
                "manga_id": str(item["manga_id"]),
                "title": titles.get(str(item["manga_id"]), ""),
                "volume": item["volume"],
            }
            for path, item in sorted(adopted.items())
            if path not in seen
        ]
        books = [book for group in preview_groups for book in group["books"]]
        return {
            "root": next(
                item for item in self.list_roots() if item["id"] == record["id"]
            ),
            "groups": preview_groups,
            "unsupported": unsupported,
            "missing": missing,
            "summary": {
                "series": len(preview_groups),
                "volumes": len(books),
                "new": sum(1 for book in books if book["status"] == "new"),
                "registered": sum(
                    1 for book in books if book["status"] == "registered"
                ),
                "duplicates": sum(
                    1 for book in books if book["status"] in {"duplicate", "owned"}
                ),
                "unresolved": sum(len(group["unresolved"]) for group in preview_groups),
                "ambiguous": sum(
                    1 for group in preview_groups if group["mapping"] == "ambiguous"
                ),
                "unsupported": len(unsupported),
                "missing": len(missing),
            },
        }

    # ------------------------------ adoption --------------------------------

    async def adopt(
        self, root_id: str, requests: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Register the chosen groups. Reads the root; never writes to it.

        Each group names its series explicitly: an existing one, or a new
        local series. Duplicates and unresolved files are reported, never
        chosen for the operator. A new series is created unmonitored, and
        adoption starts no search, grab or download.
        """

        self.service.assert_mutations_allowed(db_only=True)
        if not requests:
            raise ReadOnlyLibraryError("Choose at least one series to adopt")
        record, root = self._resolved_root(root_id)
        groups, _unsupported = await asyncio.to_thread(self._scan_groups, root)
        by_key = {group["key"]: group for group in groups}
        result: dict[str, Any] = {
            "registered": 0,
            "updated": 0,
            "unchanged": 0,
            "series": [],
            "duplicates": [],
            "unresolved": [],
            "conflicts": [],
            "errors": [],
        }
        for request in requests:
            key = str(request.get("key") or "")
            group = by_key.get(key)
            if group is None:
                result["errors"].append(
                    {
                        "group": key,
                        "error": "This group is no longer in the folder; scan again",
                    }
                )
                continue
            try:
                manga = await self._target_series(group, request)
            except (KeyError, LocalImportConflict, ReadOnlyLibraryError) as exc:
                message = "Series not found" if isinstance(exc, KeyError) else str(exc)
                result["errors"].append({"group": group["title"], "error": message})
                continue
            async with self.service._mutation_lock:
                outcome = await asyncio.to_thread(
                    self._register_group, record["id"], root, group, manga
                )
            for name in ("registered", "updated", "unchanged"):
                result[name] += outcome[name]
            for name in ("duplicates", "unresolved", "conflicts"):
                result[name].extend(outcome[name])
            result["series"].append(
                {
                    "manga_id": str(manga["id"]),
                    "title": str(manga["title"]),
                    "registered": outcome["registered"],
                }
            )
        return result

    async def _target_series(
        self, group: dict[str, Any], request: dict[str, Any]
    ) -> dict[str, Any]:
        target_id = str(request.get("target_manga_id") or "").strip()
        new_series = request.get("new_series")
        if bool(target_id) == bool(new_series):
            raise ReadOnlyLibraryError(
                "Choose an existing series or create a new local series for "
                f"{group['title']}"
            )
        if target_id:
            return self.database.get_manga(target_id)
        title = " ".join(str(new_series.get("title") or group["title"]).split())
        language = str(new_series.get("language") or "").strip()
        if not title:
            raise ReadOnlyLibraryError("A series title is required")
        if not language:
            raise ReadOnlyLibraryError("Choose the language of the new series")
        authors = [
            " ".join(str(author).split())
            for author in new_series.get("authors") or group.get("authors") or []
            if str(author).strip()
        ]
        manga = {
            "id": LibraryImporter._deterministic_manga_id(title, authors),
            "provider": "local",
            "title": title,
            "description": "",
            "cover_url": None,
            "authors": authors,
            "original_language": None,
            "status": None,
            "year": None,
            "last_volume": None,
            "last_chapter": None,
            "available_languages": [language],
            "source_url": None,
        }
        # A new local series has no download source and monitor mode "none":
        # nothing is searched for it until the operator links a source and
        # turns monitoring on.
        return await self.service.register_local_import_series(manga, language)

    def _register_group(
        self,
        root_id: str,
        root: Path,
        group: dict[str, Any],
        manga: dict[str, Any],
    ) -> dict[str, Any]:
        manga_id = str(manga["id"])
        language = str(manga.get("preferred_language") or "en")
        adopted = self._adopted_rows(root_id)
        classified = self._classify(root, group, adopted, manga_id)
        outcome: dict[str, Any] = {
            "registered": 0,
            "updated": 0,
            "unchanged": 0,
            "duplicates": [
                {**entry, "series": manga["title"]}
                for entry in classified["duplicates"]
            ],
            "unresolved": classified["unresolved"],
            "conflicts": [],
        }
        now = utc_now()
        for book in classified["books"]:
            status = book["status"]
            if status == "duplicate":
                continue
            if status == "owned":
                outcome["duplicates"].append(
                    {
                        "volume": book["volume"],
                        "paths": [book["path"]],
                        "series": manga["title"],
                        "reason": book["reason"],
                    }
                )
                continue
            if status == "conflict":
                outcome["conflicts"].append(
                    {"path": book["path"], "reason": book["reason"]}
                )
                continue
            if status == "registered":
                outcome["unchanged"] += 1
                continue
            path = self._confined(root, book["path"])
            current = path.stat()
            entry = {
                "size": _entry_size(current),
                "mtime_ns": current.st_mtime_ns,
                "inode": current.st_ino or None,
            }
            chapter_id = adopted_chapter_id(root_id, book["path"])
            with self.database.connect() as connection:
                if status == "changed":
                    connection.execute(
                        """
                        UPDATE adopted_file
                        SET size=?, mtime_ns=?, inode=?, checked_at=?
                        WHERE chapter_id=?
                        """,
                        (
                            entry["size"],
                            entry["mtime_ns"],
                            entry["inode"],
                            now,
                            chapter_id,
                        ),
                    )
                    connection.execute(
                        "UPDATE chapter_release SET pages=?, updated_at=? WHERE id=?",
                        (book.get("images"), now, chapter_id),
                    )
                    outcome["updated"] += 1
                    continue
                connection.execute(
                    """
                    INSERT INTO chapter_release (
                        id, manga_id, volume, chapter, source_chapter,
                        canonical_chapter, numbering_status, numbering_method,
                        numbering_confidence, numbering_evidence_json,
                        numbering_version, title, language, provider,
                        release_unit, groups_json, publish_at, source_url,
                        pages, version, downloaded, library_path,
                        library_sha256, local_import_sha256, first_seen_at,
                        updated_at
                    ) VALUES (?, ?, ?, NULL, NULL, NULL, 'mapped', 'adopted',
                              1.0, '{}', 1, ?, ?, ?, 'volume', '[]', NULL, '',
                              ?, 1, 1, NULL, NULL, NULL, ?, ?)
                    """,
                    (
                        chapter_id,
                        manga_id,
                        book["volume"],
                        f"Volume {book['volume']}",
                        language,
                        ADOPTED_PROVIDER,
                        book.get("images"),
                        now,
                        now,
                    ),
                )
                connection.execute(
                    """
                    INSERT INTO adopted_file (
                        chapter_id, root_id, relative_path, kind, format, size,
                        mtime_ns, inode, adopted_at, checked_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        chapter_id,
                        root_id,
                        book["path"],
                        book["kind"],
                        book["format"],
                        entry["size"],
                        entry["mtime_ns"],
                        entry["inode"],
                        now,
                        now,
                    ),
                )
            outcome["registered"] += 1
        return outcome

    @staticmethod
    def _confined(root: Path, relative: str) -> Path:
        path = root / relative
        resolved = path.resolve()
        if not _within(resolved, root.resolve()) or resolved == root.resolve():
            raise ReadOnlyLibraryError(
                f"Path escapes the read-only library: {relative}"
            )
        current = root
        for part in Path(relative).parts:
            current /= part
            if current.is_symlink():
                raise ReadOnlyLibraryError(f"Symbolic link in path: {relative}")
        return path

    # ------------------------------ inventory -------------------------------

    def volumes(
        self, *, root_id: str | None = None, manga_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Adopted books with their location and whether they can be read now."""

        clauses, parameters = [], []
        if root_id is not None:
            clauses.append("a.root_id=?")
            parameters.append(root_id)
        if manga_id is not None:
            clauses.append("c.manga_id=?")
            parameters.append(manga_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.database.connect() as connection:
            rows = connection.execute(
                f"""
                SELECT a.*, c.manga_id, c.volume, c.language, c.pages,
                       r.path AS root_path, r.label AS root_label,
                       COALESCE(NULLIF(trim(m.title_override), ''),
                                NULLIF(trim(m.metadata_title), ''),
                                m.title) AS series_title
                FROM adopted_file a
                JOIN chapter_release c ON c.id = a.chapter_id
                JOIN readonly_library_root r ON r.id = a.root_id
                JOIN manga m ON m.id = c.manga_id
                {where}
                """,
                parameters,
            ).fetchall()
        root_state: dict[str, bool] = {}
        result = []
        for row in rows:
            record = dict(row)
            root = Path(record.pop("root_path"))
            key = str(record["root_id"])
            if key not in root_state:
                root_state[key] = self._root_available(root)
            path = root / str(record["relative_path"])
            if not root_state[key]:
                state = "root_unavailable"
            else:
                try:
                    current = path.lstat()
                except OSError:
                    state = "missing"
                else:
                    if stat.S_ISLNK(current.st_mode):
                        state = "missing"
                    elif self._changed(record, current):
                        state = "changed"
                    else:
                        state = "available"
            record.update(
                {
                    "path": str(path),
                    "state": state,
                    "available": state in {"available", "changed"},
                }
            )
            result.append(record)
        result.sort(
            key=lambda item: (
                str(item["series_title"]).casefold(),
                _number_key(item["volume"]),
                str(item["relative_path"]),
            )
        )
        return result


def _number_key(value: object) -> tuple[int, float, str]:
    try:
        return (0, float(str(value)), "")
    except (TypeError, ValueError):
        return (1, 0.0, str(value or ""))


def _entry_size(current: os.stat_result) -> int:
    """The size recorded for a book; a folder of pages records zero."""

    return 0 if stat.S_ISDIR(current.st_mode) else int(current.st_size)
