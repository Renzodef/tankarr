import { locale, t } from "../i18n";

const dates = {
  en: new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" }),
  it: new Intl.DateTimeFormat("it", { dateStyle: "medium", timeStyle: "short" }),
};

export function LibraryDate({ value, estimated, updated = false }: {
  value?: string | null;
  estimated?: boolean;
  updated?: boolean;
}) {
  const date = value ? Date.parse(value) : NaN;
  if (!Number.isFinite(date)) return <span className="library-date muted small">{t("Date unavailable")}</span>;
  const when = dates[locale()].format(date);
  const label = updated ? t("Updated {date}", { date: when }) : t("Added {date}", { date: when });
  return (
    <time className="library-date muted small" dateTime={value ?? undefined}>
      {estimated ? t("{date} (estimated)", { date: label }) : label}
    </time>
  );
}
