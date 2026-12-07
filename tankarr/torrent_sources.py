from __future__ import annotations

# "nyaa" survives only as the source of records imported before direct
# Nyaa search was removed; new grabs always go through Prowlarr.
# "qbittorrent" marks a torrent a person added to the client by hand and
# then adopted into Tankarr: there is no indexer release behind it.
ADOPTED_PROVIDER = "qbittorrent"
TORRENT_IMPORT_PROVIDERS = frozenset(
    {"nyaa", "prowlarr", "internetarchive", ADOPTED_PROVIDER}
)
EXTERNAL_IMPORT_PROVIDERS = frozenset(
    {*TORRENT_IMPORT_PROVIDERS, "manual", "assembled", "translated"}
)


def torrent_source_label(source: object, indexer: object = None) -> str:
    normalized = str(source or "").casefold()
    indexer_name = " ".join(str(indexer or "").split()).strip()
    if normalized == "prowlarr":
        return f"Prowlarr · {indexer_name}" if indexer_name else "Prowlarr"
    if normalized == "nyaa":
        return "Nyaa.si · direct"
    if normalized == ADOPTED_PROVIDER:
        return "qBittorrent · added by hand"
    return indexer_name or "Torrent"
