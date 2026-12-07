// Kind of work of a series (manga, manhwa, fumetto...), as the server computes
// it, plus the Library's category filter and its remembered choice.
import { msg, t } from "./i18n";

export const SERIES_CATEGORIES = [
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
] as const;

export type SeriesCategory = (typeof SERIES_CATEGORIES)[number];

export const LIBRARY_CATEGORY_STORAGE_KEY = "tankarr.library.category.v1";

const LABELS: Record<SeriesCategory, string> = {
  manga: msg("Manga"),
  manhwa: msg("Manhwa"),
  manhua: msg("Manhua"),
  webtoon: msg("Webtoon"),
  fumetto: msg("Fumetto"),
  comic: msg("Comic"),
  bd: msg("Bande dessinée"),
  light_novel: msg("Light novel"),
  novel: msg("Novel"),
  book: msg("Book"),
  unknown: msg("Other"),
};

export function isSeriesCategory(value: unknown): value is SeriesCategory {
  return typeof value === "string" && (SERIES_CATEGORIES as readonly string[]).includes(value);
}

/** The category a series card carries; older cached responses have none. */
export function seriesCategory(manga: { category?: string | null }): SeriesCategory {
  return isSeriesCategory(manga.category) ? manga.category : "unknown";
}

export function categoryLabel(category: SeriesCategory): string {
  return t(LABELS[category]);
}

export type CategoryOption = { category: SeriesCategory; count: number };

/** One option per category found in the library, in the fixed category order. */
export function categoryOptions(items: { category: SeriesCategory }[]): CategoryOption[] {
  const counts = new Map<SeriesCategory, number>();
  for (const { category } of items) counts.set(category, (counts.get(category) ?? 0) + 1);
  return SERIES_CATEGORIES.filter((category) => counts.has(category)).map((category) => ({
    category,
    count: counts.get(category) ?? 0,
  }));
}

export function readCategoryFilter(): SeriesCategory | "" {
  try {
    const stored = window.localStorage.getItem(LIBRARY_CATEGORY_STORAGE_KEY);
    return isSeriesCategory(stored) ? stored : "";
  } catch {
    return ""; // Storage can be unavailable: no filter.
  }
}

export function saveCategoryFilter(value: SeriesCategory | ""): void {
  try {
    if (value) window.localStorage.setItem(LIBRARY_CATEGORY_STORAGE_KEY, value);
    else window.localStorage.removeItem(LIBRARY_CATEGORY_STORAGE_KEY);
  } catch {
    // The filter still works for this session when persistent storage is blocked.
  }
}
