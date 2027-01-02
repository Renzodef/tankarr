"""The edition of a series printed in the reader's own country.

A library holds one edition, often an English one. Its reader may know the
same work by the title of a local publisher. That edition is shown beside the
series: it never renames it and never changes what Tankarr looks for.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def local_edition(
    language: str,
    *,
    series_title: str,
    saved: Mapping[str, Any] | None,
    catalogue_titles: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    """What to show for ``language``; None when it is off or nothing is known.

    ``saved`` is the answer somebody recorded for this series. A title from
    the catalogue comes second: it says how the work is called, not that a
    publisher printed it. An answer can say the same: with ``printed`` false
    it is a title at most, and without one nothing is shown.
    """

    if not language:
        return None
    if saved and saved.get("language") == language:
        shown = {key: value for key, value in saved.items() if key != "printed"}
        if saved.get("printed") is not False:
            return {**shown, "source": "manual"}
        return {**shown, "source": "catalogue"} if shown.get("title") else None
    title = str((catalogue_titles or {}).get(language) or "").strip()
    if not title or title.casefold() == series_title.strip().casefold():
        return None
    return {"language": language, "title": title, "source": "catalogue"}
