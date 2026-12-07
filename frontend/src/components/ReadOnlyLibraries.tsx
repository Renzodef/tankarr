import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { Icon, LANGUAGES, Spinner, useApp } from "../components";
import { msg, t, tn } from "../i18n";
import type {
  AdoptGroupRequest,
  AdoptResult,
  AdoptedVolume,
  Manga,
  ReadOnlyBookStatus,
  ReadOnlyGroup,
  ReadOnlyLibraryRoot,
  ReadOnlyScan,
} from "../types";

const NEW_SERIES = "__new_local_series__";

const STATUS_LABELS: Record<ReadOnlyBookStatus, string> = {
  new: msg("New"),
  registered: msg("Adopted"),
  changed: msg("Changed on disk"),
  duplicate: msg("Duplicate"),
  owned: msg("Already owned"),
  conflict: msg("Adopted by another series"),
};

const STATUS_PILLS: Record<ReadOnlyBookStatus, string> = {
  new: "pill-info",
  registered: "pill-success",
  changed: "pill-warn",
  duplicate: "pill-danger",
  owned: "pill-warn",
  conflict: "pill-danger",
};

const VOLUME_STATES: Record<AdoptedVolume["state"], string> = {
  available: msg("Available"),
  changed: msg("Changed on disk"),
  missing: msg("File missing"),
  root_unavailable: msg("Library unavailable"),
};

function statusLabel(status: ReadOnlyBookStatus) {
  return t(STATUS_LABELS[status]);
}

function volumeStateLabel(state: AdoptedVolume["state"]) {
  return t(VOLUME_STATES[state]);
}

function mappingLabel(group: ReadOnlyGroup) {
  if (group.mapping === "registered") return t("Adopted by {title}", { title: group.suggested_title ?? "" });
  if (group.mapping === "matched") return t("Matches {title}", { title: group.suggested_title ?? "" });
  if (group.mapping === "ambiguous") return t("Several series match: choose one");
  return t("No matching series");
}

function initialTarget(group: ReadOnlyGroup) {
  return group.suggested_manga_id ?? (group.mapping === "new" ? NEW_SERIES : "");
}

export default function ReadOnlyLibraries({ library }: { library: Manga[] }) {
  const { notify } = useApp();
  const [roots, setRoots] = useState<ReadOnlyLibraryRoot[] | null>(null);
  const [path, setPath] = useState("");
  const [busy, setBusy] = useState(false);
  const [scan, setScan] = useState<ReadOnlyScan | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [targets, setTargets] = useState<Record<string, string>>({});
  const [language, setLanguage] = useState("en");
  const [result, setResult] = useState<AdoptResult | null>(null);
  const [volumes, setVolumes] = useState<{ root: ReadOnlyLibraryRoot; items: AdoptedVolume[] } | null>(null);

  const sortedLibrary = useMemo(
    () => [...library].sort((left, right) => left.title.localeCompare(right.title)),
    [library],
  );

  const refresh = useCallback(async () => {
    try {
      setRoots((await api.readOnlyLibraries()).roots);
    } catch (caught) {
      notify("error", String(caught));
      setRoots([]);
    }
  }, [notify]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    try {
      await action();
    } catch (caught) {
      notify("error", caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(false);
    }
  };

  const addRoot = () =>
    run(async () => {
      await api.readOnlyLibraryAdd(path.trim());
      setPath("");
      await refresh();
    });

  const removeRoot = (root: ReadOnlyLibraryRoot) => {
    if (
      !window.confirm(
        t("Forget {label} and its {count} adopted volumes? The files stay where they are.", {
          label: root.label,
          count: root.volumes,
        }),
      )
    ) {
      return;
    }
    void run(async () => {
      await api.readOnlyLibraryRemove(root.id);
      if (scan?.root.id === root.id) setScan(null);
      if (volumes?.root.id === root.id) setVolumes(null);
      await refresh();
    });
  };

  const scanRoot = (root: ReadOnlyLibraryRoot) =>
    run(async () => {
      setResult(null);
      setVolumes(null);
      const preview = await api.readOnlyLibraryScan(root.id);
      setScan(preview);
      setTargets(Object.fromEntries(preview.groups.map((group) => [group.key, initialTarget(group)])));
      setSelected(
        new Set(
          preview.groups
            .filter((group) => group.books.some((book) => book.status === "new" || book.status === "changed"))
            .filter((group) => group.mapping !== "ambiguous")
            .map((group) => group.key),
        ),
      );
    });

  const showVolumes = (root: ReadOnlyLibraryRoot) =>
    run(async () => {
      setScan(null);
      setVolumes({ root, items: (await api.readOnlyLibraryVolumes(root.id)).volumes });
    });

  const chosen = scan ? scan.groups.filter((group) => selected.has(group.key)) : [];
  const unmapped = chosen.filter((group) => !targets[group.key]);

  const adopt = () =>
    run(async () => {
      if (!scan) return;
      const groups: AdoptGroupRequest[] = chosen.map((group) =>
        targets[group.key] === NEW_SERIES
          ? { key: group.key, new_series: { title: group.title, language, authors: group.authors } }
          : { key: group.key, target_manga_id: targets[group.key] },
      );
      const adopted = await api.readOnlyLibraryAdopt(scan.root.id, groups);
      setResult(adopted);
      await refresh();
      const preview = await api.readOnlyLibraryScan(scan.root.id);
      setScan(preview);
      setTargets(Object.fromEntries(preview.groups.map((group) => [group.key, initialTarget(group)])));
      setSelected(new Set());
    });

  const toggle = (key: string) =>
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });

  return (
    <section className="panel readonly-libraries">
      <header className="readonly-heading">
        <h2>{t("Read-only libraries")}</h2>
        <p className="muted small">
          {t(
            "Adopt an existing collection in place. Tankarr reads it and records its volumes as owned, without copying, moving, renaming or changing any file. New downloads still go to the managed library.",
          )}
        </p>
      </header>

      <div className="readonly-add">
        <input
          className="input"
          value={path}
          placeholder="/path/to/comics"
          aria-label={t("Folder of the existing library")}
          onChange={(event) => setPath(event.target.value)}
          disabled={busy}
        />
        <button type="button" className="btn" onClick={() => void addRoot()} disabled={busy || !path.trim()}>
          <Icon name="add" /> {t("Add read-only library")}
        </button>
      </div>

      {roots === null ? (
        <Spinner />
      ) : roots.length === 0 ? (
        <p className="muted small">{t("No read-only library yet.")}</p>
      ) : (
        <ul className="readonly-roots">
          {roots.map((root) => (
            <li key={root.id} className="readonly-root">
              <div>
                <strong>{root.label}</strong> <span className="muted small">{root.path}</span>
                <div className="small">
                  <span className={`pill ${root.available ? "pill-success" : "pill-danger"}`}>
                    {root.available ? t("Available") : t("Unavailable")}
                  </span>{" "}
                  {tn(root.volumes, "{count} adopted volume", "{count} adopted volumes")}
                  {root.writable ? (
                    <span className="warn-text">
                      {" · "}
                      {t("Tankarr never writes here, but its user could: mount the folder read-only for a hard guarantee.")}
                    </span>
                  ) : null}
                </div>
              </div>
              <div className="toolbar-group">
                <button type="button" className="btn" onClick={() => void scanRoot(root)} disabled={busy || !root.available}>
                  <Icon name="search" /> {t("Scan")}
                </button>
                <button type="button" className="btn" onClick={() => void showVolumes(root)} disabled={busy || !root.volumes}>
                  <Icon name="library" /> {t("Volumes")}
                </button>
                <button type="button" className="btn-icon" title={t("Forget this library")} onClick={() => removeRoot(root)} disabled={busy}>
                  <Icon name="trash" />
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}

      {result ? (
        <div className="readonly-result small">
          <strong>
            {t("Adopted {registered} volumes ({updated} updated, {unchanged} already adopted).", {
              registered: result.registered,
              updated: result.updated,
              unchanged: result.unchanged,
            })}
          </strong>
          {result.duplicates.map((item) => (
            <div key={`${item.volume}-${item.paths.join("|")}`} className="warn-text">
              {t("Volume {volume} not adopted: {reason}", { volume: item.volume, reason: item.reason })} · {item.paths.join(", ")}
            </div>
          ))}
          {[...result.conflicts, ...result.unresolved].map((item) => (
            <div key={item.path} className="muted">
              {item.path}: {item.reason}
            </div>
          ))}
          {result.errors.map((item) => (
            <div key={item.group} className="warn-text">
              {item.group}: {item.error}
            </div>
          ))}
        </div>
      ) : null}

      {volumes ? (
        <table className="table readonly-volumes">
          <thead>
            <tr>
              <th>{t("Series")}</th>
              <th>{t("Volume")}</th>
              <th>{t("Location")}</th>
              <th>{t("State")}</th>
            </tr>
          </thead>
          <tbody>
            {volumes.items.map((item) => (
              <tr key={item.chapter_id}>
                <td>{item.series_title}</td>
                <td>{item.volume}</td>
                <td className="muted small">{item.relative_path}</td>
                <td>
                  <span className={`pill ${item.available ? "pill-success" : "pill-danger"}`}>{volumeStateLabel(item.state)}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}

      {scan ? (
        <div className="readonly-preview">
          <div className="toolbar-group readonly-preview-actions">
            <span className="muted small">
              {t("{series} series · {volumes} volumes · {fresh} new · {duplicates} duplicates · {unresolved} unresolved · {unsupported} unsupported", {
                series: scan.summary.series,
                volumes: scan.summary.volumes,
                fresh: scan.summary.new,
                duplicates: scan.summary.duplicates,
                unresolved: scan.summary.unresolved,
                unsupported: scan.summary.unsupported,
              })}
            </span>
            <label className="field">
              <span className="field-label">{t("Language of new series")}</span>
              <select className="input" value={language} onChange={(event) => setLanguage(event.target.value)} disabled={busy}>
                {LANGUAGES.map(([code, name]) => (
                  <option key={code} value={code}>
                    {t(name)}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => void adopt()}
              disabled={busy || !chosen.length || unmapped.length > 0}
            >
              <Icon name="check" /> {t("Adopt {count} selected", { count: chosen.length })}
            </button>
          </div>
          <p className="muted small">
            {t("New series are created unmonitored. Adopting starts no search or download; turn monitoring on for a series to acquire its missing volumes.")}
          </p>

          {scan.groups.map((group) => {
            const target = targets[group.key] ?? "";
            const candidateIds = new Set(group.candidates.map((item) => item.id));
            return (
              <section key={group.key} className={`import-group ${selected.has(group.key) ? "" : "disabled"}`}>
                <header className="import-group-heading">
                  <label className="checkbox-row">
                    <input type="checkbox" checked={selected.has(group.key)} onChange={() => toggle(group.key)} disabled={busy} />
                    <strong>{group.title}</strong>
                  </label>
                  <span className={`small ${group.mapping === "ambiguous" ? "warn-text" : "muted"}`}>{mappingLabel(group)}</span>
                </header>
                <label className="field import-target-field">
                  <span className="field-label">{t("Target series")}</span>
                  <select
                    className="input"
                    value={target}
                    onChange={(event) => setTargets((current) => ({ ...current, [group.key]: event.target.value }))}
                    disabled={busy || group.mapping === "registered"}
                  >
                    <option value="">{t("Select a series…")}</option>
                    <option value={NEW_SERIES}>{t("Create new local series")}</option>
                    {group.candidates.map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.title} · {item.language.toUpperCase()}
                      </option>
                    ))}
                    {sortedLibrary
                      .filter((item) => !candidateIds.has(item.id))
                      .map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.title} · {item.preferred_language.toUpperCase()}
                        </option>
                      ))}
                  </select>
                </label>
                <ul className="readonly-books small">
                  {group.books.map((book) => (
                    <li key={book.path}>
                      <span className={`pill ${STATUS_PILLS[book.status]}`}>{statusLabel(book.status)}</span>{" "}
                      {t("Volume {volume}", { volume: book.volume })} <span className="muted">{book.path}</span>
                    </li>
                  ))}
                  {group.unresolved.map((item) => (
                    <li key={item.path} className="muted">
                      {item.path}: {item.reason}
                    </li>
                  ))}
                </ul>
              </section>
            );
          })}

          {scan.missing.length ? (
            <details className="small">
              <summary>{tn(scan.missing.length, "{count} adopted file is missing", "{count} adopted files are missing")}</summary>
              <ul>
                {scan.missing.map((item) => (
                  <li key={item.path}>
                    {item.title} · {t("Volume {volume}", { volume: item.volume })} · <span className="muted">{item.path}</span>
                  </li>
                ))}
              </ul>
            </details>
          ) : null}
          {scan.unsupported.length ? (
            <details className="small">
              <summary>{tn(scan.unsupported.length, "{count} file not adopted", "{count} files not adopted")}</summary>
              <ul>
                {scan.unsupported.map((item) => (
                  <li key={item.path}>
                    <span className="muted">{item.path}</span>: {item.reason}
                  </li>
                ))}
              </ul>
            </details>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
