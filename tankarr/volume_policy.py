"""Enforce complete volumes only: one guard for every acquisition path.

The preferred unit and a series' own unit are preferences: the selector
follows them, but a fallback (chapter recovery for a missing book, an
indexer chapter search, a failover, a manual retry) can still queue a
chapter. With ``TANKARR_ENFORCE_COMPLETE_VOLUMES`` on, nothing but a whole
volume or a pack of identified volumes, in the series' own language, may
become a download. Every place that creates or restarts a download asks
these functions, so a path added later cannot forget the policy.

A volume that no source offers stays Wanted: the policy never falls back to
chapters or to another language.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from tankarr.release_kind import classify_release
from tankarr.series_unit import is_volume_release

POLICY_NAME = "Complete volumes only"


class VolumesOnlyRefusal(ValueError):
    """A release the complete-volumes-only policy does not let through.

    A ``ValueError`` so every caller that already skips a release the queue
    refuses (and every API route that answers 409) handles it unchanged.
    """


def _language_refusal(release_language: object, series_language: object) -> str | None:
    release = str(release_language or "").strip().casefold()
    series = str(series_language or "").strip().casefold()
    if release and series and release != series:
        return (
            f"{POLICY_NAME}: this release is in '{release}' and the series is "
            f"followed in '{series}'; no other language is used as a fallback"
        )
    return None


def source_release_refusal(
    release: Mapping[str, Any], *, series_language: object = None
) -> str | None:
    """Why a source release (a ``chapter_release`` row) may not be queued.

    ``None`` means it is a whole volume in the series' language.
    """

    refusal = _language_refusal(release.get("language"), series_language)
    if refusal:
        return refusal
    if not is_volume_release(dict(release)):
        return (
            f"{POLICY_NAME}: this is a chapter release, not a whole volume; "
            "the volume stays Wanted until a complete one is offered"
        )
    return None


def indexer_release_refusal(
    release: Mapping[str, Any], *, series_language: object = None
) -> str | None:
    """Why an indexer or archive release may not be grabbed.

    Accepted: a release that names one volume, or a range of volumes, and no
    chapter. Chapters, chapter bundles, other editions, foreign-language
    releases and names that identify no volume are refused.
    """

    language = str(release.get("language") or "en")
    refusal = _language_refusal(language, series_language)
    if refusal:
        return refusal
    if str(release.get("chapter") or release.get("chapter_hint") or "").strip():
        return (
            f"{POLICY_NAME}: this release names a chapter, not a whole volume; "
            "the volume stays Wanted"
        )
    size = release.get("size_bytes")
    kind = classify_release(
        title=str(release.get("title") or ""),
        size_bytes=int(size) if size else None,
        language=str(series_language or language),
    )
    if kind.kind in {"volume", "pack"}:
        return None
    if kind.kind == "chapter":
        reason = "this release is a chapter, not a whole volume"
    elif kind.kind == "rejected":
        reason = "; ".join(kind.evidence) or "this release is not the series' edition"
    else:
        reason = "this release does not identify a complete volume"
    return f"{POLICY_NAME}: {reason}; the volume stays Wanted"


__all__ = [
    "POLICY_NAME",
    "VolumesOnlyRefusal",
    "indexer_release_refusal",
    "source_release_refusal",
]
