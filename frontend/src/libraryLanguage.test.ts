import { beforeEach, expect, it, vi } from "vitest";
import {
  LIBRARY_LANGUAGE_STORAGE_KEY,
  languageOptions,
  readLanguageFilter,
  saveLanguageFilter,
} from "./libraryLanguage";

beforeEach(() => window.localStorage.clear());

it("lists each language once with its count, most common first", () => {
  const items = ["en", "it", "en", "ja", "en", "it", ""].map((language) => ({ language }));
  expect(languageOptions(items)).toEqual([
    { code: "en", count: 3 },
    { code: "it", count: 2 },
    { code: "ja", count: 1 },
  ]);
});

it("breaks ties by code and copes with an empty library", () => {
  expect(languageOptions([{ language: "it" }, { language: "en" }]).map((o) => o.code)).toEqual(["en", "it"]);
  expect(languageOptions([])).toEqual([]);
});

it("remembers the chosen language and clears it", () => {
  expect(readLanguageFilter()).toBe("");
  saveLanguageFilter("it");
  expect(readLanguageFilter()).toBe("it");
  saveLanguageFilter("");
  expect(window.localStorage.getItem(LIBRARY_LANGUAGE_STORAGE_KEY)).toBeNull();
  expect(readLanguageFilter()).toBe("");
});

it("ignores a stored value that is not a language code", () => {
  window.localStorage.setItem(LIBRARY_LANGUAGE_STORAGE_KEY, "<script>");
  expect(readLanguageFilter()).toBe("");
});

it("keeps working when storage is blocked", () => {
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
    throw new Error("blocked");
  });
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("blocked");
  });
  expect(readLanguageFilter()).toBe("");
  expect(() => saveLanguageFilter("en")).not.toThrow();
  vi.restoreAllMocks();
});
