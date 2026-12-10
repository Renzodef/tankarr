"""Kind of work shown in the Library: manga, manhwa, fumetto, light novel...

A category chosen by hand (``category_override``) decides first; then the
catalogue subtype; otherwise the work family
(``content_kind``) together with the original language; otherwise the
original language alone.
"""

from __future__ import annotations

import re
from typing import Any, Literal, get_args

SeriesCategory = Literal[
    "manga",
    "manhwa",
    "manhua",
    "webtoon",
    "fumetto",
    "comic",
    "bd",
    "light_novel",
    "novel",
    "book",
    "unknown",
]
SERIES_CATEGORIES: tuple[str, ...] = get_args(SeriesCategory)

_OWN_SUBTYPES = {"manhwa", "manhua", "light_novel", "novel"}
_MANGA_SUBTYPES = {"manga", "one_shot", "doujinshi", "oel"}
_COMIC_SUBTYPES = {"comic", "comics", "graphic_novel"}
_WEBTOON_BY_LANGUAGE = {"ko": "manhwa", "zh": "manhua"}
_COMIC_BY_LANGUAGE = {
    "it": "fumetto",
    "fr": "bd",
    "ja": "manga",
    "ko": "manhwa",
    "zh": "manhua",
}
_BY_LANGUAGE = {
    "ja": "manga",
    "ko": "manhwa",
    "zh": "manhua",
    "it": "fumetto",
    "fr": "bd",
}


def _text(value: object) -> str:
    return str(value or "").strip().casefold()


def series_category(
    manga: dict[str, Any], metadata: dict[str, Any] | None = None
) -> str:
    """Return one of ``SERIES_CATEGORIES`` for a series and its catalogue data."""

    override = _text(manga.get("category_override"))
    if override in SERIES_CATEGORIES:
        return override

    meta = metadata if isinstance(metadata, dict) else {}
    classification = meta.get("classification")
    classification = classification if isinstance(classification, dict) else {}
    kind = _text(
        classification.get("kind")
        or meta.get("content_kind")
        or manga.get("content_kind")
    )
    subtype = re.sub(
        r"[\s-]+",
        "_",
        _text(
            classification.get("subtype")
            or meta.get("work_type")
            or manga.get("work_type")
        ),
    )
    language = re.split(
        r"[-_]",
        _text(meta.get("original_language") or manga.get("original_language")),
    )[0]

    if subtype in _OWN_SUBTYPES:
        return subtype
    if subtype in _MANGA_SUBTYPES:
        return "manga"
    if subtype in _COMIC_SUBTYPES:
        kind = "comic"
    if kind == "manga":
        return "manga"
    if kind == "webtoon":
        return _WEBTOON_BY_LANGUAGE.get(language, "webtoon")
    if kind == "comic":
        return _COMIC_BY_LANGUAGE.get(language, "comic")
    if kind == "book":
        return "light_novel" if language == "ja" else "book"
    return _BY_LANGUAGE.get(language, "unknown")
