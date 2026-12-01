// Language filter of the library page: which languages the library holds, and the remembered choice.

export const LIBRARY_LANGUAGE_STORAGE_KEY = "tankarr.library.language.v1";

export type LanguageOption = { code: string; count: number };

/** One option per language found in the library, most common first (ties by code). */
export function languageOptions(items: { language: string }[]): LanguageOption[] {
  const counts = new Map<string, number>();
  for (const { language } of items) {
    if (language) counts.set(language, (counts.get(language) ?? 0) + 1);
  }
  return [...counts.entries()]
    .map(([code, count]) => ({ code, count }))
    .sort((a, b) => b.count - a.count || a.code.localeCompare(b.code));
}

export function readLanguageFilter(): string {
  try {
    const stored = window.localStorage.getItem(LIBRARY_LANGUAGE_STORAGE_KEY);
    return typeof stored === "string" && /^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$/.test(stored) ? stored : "";
  } catch {
    return ""; // Storage can be unavailable: no filter.
  }
}

export function saveLanguageFilter(value: string): void {
  try {
    if (value) window.localStorage.setItem(LIBRARY_LANGUAGE_STORAGE_KEY, value);
    else window.localStorage.removeItem(LIBRARY_LANGUAGE_STORAGE_KEY);
  } catch {
    // The filter still works for this session when persistent storage is blocked.
  }
}
