"""The edition of the reader's own country, shown beside the series."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_native_reader import seed_reader, wait_for_library

from tankarr.config import Settings
from tankarr.library_snapshot import changed_inputs
from tankarr.local_edition import local_edition
from tankarr.reader_app import library_item
from tankarr.settings_store import EDITABLE_SETTINGS

SAVED = {"language": "it", "title": "Il titolo", "publisher": "Editore", "volumes": 2}


@pytest.mark.parametrize(
    ("language", "saved", "titles", "expected"),
    [
        ("", SAVED, {"it": "Titolo"}, None),
        ("it", None, None, None),
        ("it", None, {"it": "Titolo"}, ("Titolo", "catalogue")),
        ("it", SAVED, {"it": "Titolo"}, ("Il titolo", "manual")),
        # An answer for another country says nothing about this one.
        ("fr", SAVED, {"it": "Titolo"}, None),
        ("fr", SAVED, {"fr": "Titre"}, ("Titre", "catalogue")),
        # The same name twice tells nothing.
        ("it", None, {"it": "work"}, None),
        # Nobody printed it there: the catalogue's title is not shown either.
        ("it", {"language": "it", "printed": False}, {"it": "Titolo"}, None),
        ("fr", {"language": "it", "printed": False}, {"fr": "T"}, ("T", "catalogue")),
        # Known by a title, never printed: shown as a title, not as an edition.
        (
            "it",
            {"language": "it", "printed": False, "title": "Il titolo"},
            {"it": "Titolo"},
            ("Il titolo", "catalogue"),
        ),
    ],
)
def test_what_is_shown(language, saved, titles, expected):
    shown = local_edition(
        language, series_title="Work", saved=saved, catalogue_titles=titles
    )
    assert (shown and (shown["title"], shown["source"])) == expected


def test_it_is_off_until_a_language_is_chosen(monkeypatch):
    monkeypatch.delenv("TANKARR_LOCAL_EDITION_LANGUAGE", raising=False)
    assert Settings().local_edition_language == ""
    assert "local_edition_language" in EDITABLE_SETTINGS


def test_record_show_search_and_forget_an_edition(tmp_path: Path):
    app, database = seed_reader(tmp_path)
    settings = app.state.settings
    database.save_metadata_source_record(
        "series-1",
        entity_type="series",
        entity_key="series-1",
        source="mangabaka",
        external_id="1",
        match_confidence=1.0,
        match_reason="test",
        data={"status": "ended", "localized_titles": {"it": "Titolo di catalogo"}},
        raw={},
    )
    inputs = changed_inputs(database, ["series-1"])["series-1"]
    assert inputs["catalogue_titles"] == {"it": "Titolo di catalogo"}
    assert inputs["publication_signals"] == {"mangabaka": "ended"}

    with TestClient(app) as client:
        wait_for_library(client)

        def card():
            return client.get("/api/manga").json()[0]

        def record(value):
            return client.patch("/api/manga/series-1", json={"local_edition": value})

        assert card()["local_edition"] is None
        assert record({"title": "Il titolo"}).status_code == 409

        settings.local_edition_language = "it"
        assert card()["local_edition"]["title"] == "Titolo di catalogo"

        edition = {"title": "Il titolo", "publisher": "Editore", "volumes": 2}
        answer = record({**edition, "status": "completed"})
        expected = {
            **edition,
            "status": "completed",
            "language": "it",
            "source": "manual",
        }
        assert answer.status_code == 200
        assert answer.json()["local_edition"] == expected
        assert answer.json()["title"] == "Reader Example"
        assert card()["local_edition"] == expected
        assert client.get("/api/manga/series-1").json()["local_edition"] == expected

        shown = library_item(card())
        assert shown["local_edition"] == expected
        assert "Il titolo" in shown["aliases"]

        announced = record({"title": "x", "status": "announced"})
        assert announced.json()["local_edition"]["status"] == "announced"
        assert record({"title": "x", "status": "unknown"}).status_code == 422
        assert record({"title": "x", "url": "javascript:alert(1)"}).status_code == 422

        assert record({"publisher": "Editore"}).status_code == 422
        assert record({"printed": False, "publisher": "Editore"}).status_code == 422
        card_url = "https://example.com/card"
        named = record({"printed": False, "title": "Il titolo", "url": card_url})
        assert named.json()["local_edition"] == {
            "language": "it",
            "title": "Il titolo",
            "url": card_url,
            "source": "catalogue",
        }
        assert record({"printed": False}).json()["local_edition"] is None
        assert card()["local_edition"] is None
        assert "local_edition" not in library_item(card())

        assert record("automatic").json()["local_edition"]["source"] == "catalogue"

        settings.local_edition_language = ""
        assert card()["local_edition"] is None
        assert "local_edition" not in library_item(card())
