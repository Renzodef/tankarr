import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { Icon, formatBytes, useApp } from "../components";
import { t, tn } from "../i18n";
import type { ForeignTorrent } from "../types";
import { useLibrary } from "../useLibrary";

/** Normalised words of a title, for a best-guess series per torrent. */
function words(value: string) {
  return value.toLocaleLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
}

/**
 * Torrents someone added to qBittorrent by hand in Tankarr's category. Each
 * can be adopted into a series; from then on it is a normal download.
 */
export default function ForeignTorrents({ onAdopted }: { onAdopted?: () => void }) {
  const { notify } = useApp();
  const { data: library } = useLibrary();
  const [items, setItems] = useState<ForeignTorrent[]>([]);
  const [choices, setChoices] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setItems(await api.foreignTorrents());
    } catch {
      // qBittorrent unreachable or not configured: the system alerts cover it.
      setItems([]);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const series = useMemo(
    () =>
      (library ?? [])
        .filter((manga) => manga.preferred_language === "en")
        .sort((left, right) => left.title.localeCompare(right.title)),
    [library],
  );

  const guess = useCallback(
    (name: string) => {
      const haystack = words(name);
      let best = "";
      let length = 0;
      for (const manga of series) {
        const needle = words(manga.title);
        if (needle && haystack.includes(needle) && needle.length > length) {
          best = manga.id;
          length = needle.length;
        }
      }
      return best;
    },
    [series],
  );

  if (!items.length) return null;

  async function adopt(item: ForeignTorrent) {
    const mangaId = choices[item.info_hash] ?? guess(item.name);
    if (!mangaId) return;
    setBusy(item.info_hash);
    try {
      await api.adoptForeignTorrent(item.info_hash, mangaId);
      notify("success", t("Torrent adopted: it now appears in the queue."));
      await refresh();
      onAdopted?.();
    } catch (caught) {
      notify("error", String(caught));
    } finally {
      setBusy(null);
    }
  }

  return (
    <section className="panel foreign-torrents" aria-label={t("Torrents added by hand")}>
      <h2>{t("Torrents added by hand")}</h2>
      <p className="muted">
        {tn(
          items.length,
          "{count} torrent in Tankarr's qBittorrent category was not added by Tankarr. Choose its series to track it here and import it like any other download.",
          "{count} torrents in Tankarr's qBittorrent category were not added by Tankarr. Choose their series to track them here and import them like any other download.",
        )}
      </p>
      <ul className="foreign-torrent-list">
        {items.map((item) => {
          const selected = choices[item.info_hash] ?? guess(item.name);
          return (
            <li key={item.info_hash} className="foreign-torrent">
              <div>
                <strong>{item.name}</strong>
                <div className="muted">
                  {formatBytes(item.size_bytes)} · {Math.round(item.progress * 100)}%
                </div>
              </div>
              <select
                className="input"
                value={selected}
                aria-label={t("Series for {name}", { name: item.name })}
                onChange={(event) =>
                  setChoices((current) => ({ ...current, [item.info_hash]: event.target.value }))
                }
              >
                <option value="">{t("Choose a series…")}</option>
                {series.map((manga) => (
                  <option key={manga.id} value={manga.id}>
                    {manga.title}
                  </option>
                ))}
              </select>
              <button
                type="button"
                className="btn"
                disabled={!selected || busy !== null}
                onClick={() => void adopt(item)}
              >
                <Icon name="add" /> {t("Adopt")}
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
