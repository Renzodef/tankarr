import { languageName } from "./components";
import { msg, t, tn } from "./i18n";
import type { LocalEdition } from "./types";

const STATUS_LABELS: Record<NonNullable<LocalEdition["status"]>, string> = {
  announced: msg("Announced"),
  ongoing: msg("Continuing"),
  completed: msg("Ended"),
  hiatus: msg("Hiatus"),
  cancelled: msg("Cancelled"),
};

/** One line on the edition of the reader's own country. A catalogue title alone does not prove one was printed. */
export function localEditionLabel(edition: LocalEdition | null | undefined): string | null {
  if (!edition) return null;
  const language = languageName(edition.language);
  if (edition.source === "catalogue") return t("Title in {language}: {title}", { language, title: edition.title });
  const details = [
    edition.title,
    edition.publisher,
    edition.volumes ? tn(edition.volumes, "{count} volume", "{count} volumes") : null,
    edition.status ? t(STATUS_LABELS[edition.status]) : null,
  ];
  return t("Edition in {language}: {details}", { language, details: details.filter(Boolean).join(" · ") });
}
