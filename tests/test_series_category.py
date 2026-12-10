"""The Library groups series by kind of work: manga, manhwa, manhua, comic, novel."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tankarr.app import create_app
from tankarr.config import Settings
from tankarr.series_category import SERIES_CATEGORIES, series_category
from tests.test_deletion import (
    add_downloaded_chapter,
    chapter,
    manga,
    provision_library_identity,
)


def classified(kind=None, subtype=None, language=None):
    return {
        "classification": {"kind": kind, "subtype": subtype},
        "original_language": language,
    }


@pytest.mark.parametrize(
    "subtype, expected",
    [
        ("Manhwa", "manhwa"),
        ("Manhua", "manhua"),
        ("Light Novel", "novel"),
        ("light-novel", "novel"),
        ("Web Novel", "novel"),
        ("Novel", "novel"),
        ("Manga", "manga"),
        ("One Shot", "manga"),
        ("Doujinshi", "manga"),
        ("OEL", "manga"),
    ],
)
def test_the_catalogue_subtype_decides_first(subtype, expected):
    # A Korean-language webtoon kind does not override an explicit subtype.
    assert series_category({}, classified("webtoon", subtype, "it")) == expected


@pytest.mark.parametrize(
    "kind, language, expected",
    [
        ("webtoon", "ko", "manhwa"),
        ("webtoon", "zh", "manhua"),
        ("webtoon", "ja", "manga"),
        ("webtoon", "en", "comic"),
        ("webtoon", None, "comic"),
        ("comic", "it", "comic"),
        ("comic", "fr", "comic"),
        ("comic", "es", "comic"),
        ("comic", "ja", "manga"),
        ("comic", "ko", "manhwa"),
        ("comic", "zh-hk", "manhua"),
        ("comic", "en", "comic"),
        ("book", "ja", "novel"),
        ("book", "en", "novel"),
        ("manga", "ko", "manga"),
        ("unknown", "ja", "manga"),
        ("unknown", "ko", "manhwa"),
        ("unknown", "zh", "manhua"),
        ("unknown", "it", "comic"),
        ("unknown", "fr", "comic"),
        ("unknown", "en", "unknown"),
        (None, None, "unknown"),
    ],
)
def test_the_family_and_original_language_decide_next(kind, language, expected):
    assert series_category({}, classified(kind, None, language)) == expected


def test_a_comic_subtype_reads_the_language_like_a_comic():
    metadata = classified("book", "Graphic Novel", "fr")
    assert series_category({}, metadata) == "comic"


def test_the_series_row_fills_in_what_the_catalogue_lacks():
    assert series_category({"original_language": "ko"}, None) == "manhwa"
    assert series_category({"original_language": "it"}, {"content_kind": "comic"}) == (
        "comic"
    )
    assert series_category({}, {"work_type": "Manhua"}) == "manhua"
    # The catalogue's corroborated language wins over the stored one.
    assert series_category(
        {"original_language": "ja"}, {"original_language": "ko"}
    ) == ("manhwa")


def test_every_answer_is_a_known_category():
    samples = [
        series_category({}, classified(kind, subtype, language))
        for kind in ("manga", "webtoon", "comic", "book", "unknown", None)
        for subtype in ("Manhwa", "Novel", "Comic", "Webtoon", None)
        for language in ("ja", "ko", "zh", "it", "fr", "en", None)
    ]
    assert set(samples) <= set(SERIES_CATEGORIES)


@pytest.fixture
def library_client(tmp_path):
    settings = Settings(
        data_dir=tmp_path / "data", library_dir=tmp_path / "library", reader_kind="none"
    )
    provision_library_identity(settings)
    app = create_app(settings)
    database = app.state.database
    add_downloaded_chapter(database, settings.library_dir, manga(), chapter("c1", "1"))
    client = TestClient(app)
    try:
        yield client, database
    finally:
        client.close()


def test_the_library_and_the_series_page_carry_the_category(library_client):
    client, database = library_client
    card = next(
        item for item in client.get("/api/manga").json() if item["id"] == "manga-1"
    )
    assert card["category"] == "manga"  # the stored language is Japanese

    database.save_series_metadata(
        "manga-1",
        {
            "content_kind": "comic",
            "classification": {"kind": "comic", "subtype": "Comic"},
            "original_language": "it",
        },
        artwork_path=None,
        artwork_sha256=None,
        artwork_media_type=None,
        source_status=[],
    )
    card = next(
        item
        for item in client.get("/api/manga?fresh=true").json()
        if item["id"] == "manga-1"
    )
    page = client.get("/api/manga/manga-1").json()
    assert card["category"] == "comic"
    assert page["category"] == "comic"


def test_a_category_chosen_by_hand_decides_first():
    metadata = classified("comic", "Manhwa", "ko")
    assert series_category({"category_override": "comic"}, metadata) == "comic"
    assert series_category({"category_override": "Novel"}, None) == "novel"
    # Overrides saved by earlier releases fold into the current categories.
    assert series_category({"category_override": "fumetto"}, None) == "comic"
    assert series_category({"category_override": "light_novel"}, None) == "novel"
    # An empty or unknown override leaves the catalogue in charge.
    assert series_category({"category_override": None}, metadata) == "manhwa"
    assert series_category({"category_override": "poster"}, metadata) == "manhwa"


def test_the_category_override_is_saved_shown_and_cleared(library_client):
    client, database = library_client
    assert client.get("/api/manga/manga-1").json()["category_override"] is None

    response = client.patch("/api/manga/manga-1", json={"category_override": "comic"})
    assert response.status_code == 200
    assert response.json()["category_override"] == "comic"
    assert response.json()["category"] == "comic"
    page = client.get("/api/manga/manga-1").json()
    assert page["category_override"] == "comic"
    assert page["category"] == "comic"
    card = next(
        item
        for item in client.get("/api/manga?fresh=true").json()
        if item["id"] == "manga-1"
    )
    assert card["category"] == "comic"

    # Other changes leave the override alone.
    client.patch("/api/manga/manga-1", json={"status_override": "ended"})
    assert client.get("/api/manga/manga-1").json()["category"] == "comic"

    response = client.patch("/api/manga/manga-1", json={"category_override": None})
    assert response.status_code == 200
    assert response.json()["category_override"] is None
    assert response.json()["category"] == "manga"

    client.patch("/api/manga/manga-1", json={"category_override": "novel"})
    response = client.patch(
        "/api/manga/manga-1", json={"category_override": "automatic"}
    )
    assert response.json()["category_override"] is None
    assert response.json()["category"] == "manga"


def test_an_unknown_category_override_is_refused(library_client):
    client, database = library_client
    response = client.patch("/api/manga/manga-1", json={"category_override": "poster"})
    assert response.status_code == 422
    assert database.get_manga("manga-1")["category_override"] is None
    with pytest.raises(ValueError):
        database.update_manga("manga-1", {"category_override": "poster"})


def test_the_category_override_is_in_the_api_schema(library_client):
    client, _ = library_client
    schema = client.get("/openapi.json").json()
    field = schema["components"]["schemas"]["UpdateMangaRequest"]["properties"][
        "category_override"
    ]
    assert "comic" in str(field) and "automatic" in str(field)


def test_only_five_categories_remain():
    assert SERIES_CATEGORIES == (
        "manga",
        "manhwa",
        "manhua",
        "comic",
        "novel",
        "unknown",
    )


def test_a_retired_category_is_refused_by_the_api(library_client):
    client, database = library_client
    response = client.patch("/api/manga/manga-1", json={"category_override": "fumetto"})
    assert response.status_code == 422
    assert database.get_manga("manga-1")["category_override"] is None
