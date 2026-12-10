import { beforeEach, expect, it, vi } from "vitest";
import {
  LIBRARY_CATEGORY_STORAGE_KEY,
  categoryLabel,
  categoryOptions,
  readCategoryFilter,
  saveCategoryFilter,
  seriesCategory,
} from "./seriesCategory";

beforeEach(() => window.localStorage.clear());

it("reads the server's category and treats anything else as other", () => {
  expect(seriesCategory({ category: "manhwa" })).toBe("manhwa");
  expect(seriesCategory({ category: "comics" })).toBe("unknown");
  expect(seriesCategory({})).toBe("unknown");
  expect(categoryLabel("comic")).toBe("Comic");
  expect(categoryLabel("unknown")).toBe("Other");
});

it("lists each category once with its count, in the fixed order", () => {
  const items = (["novel", "manga", "comic", "manga", "unknown"] as const).map((category) => ({ category }));
  expect(categoryOptions(items)).toEqual([
    { category: "manga", count: 2 },
    { category: "comic", count: 1 },
    { category: "novel", count: 1 },
    { category: "unknown", count: 1 },
  ]);
  expect(categoryOptions([])).toEqual([]);
});

it("remembers the chosen category, clears it and ignores stale values", () => {
  expect(readCategoryFilter()).toBe("");
  saveCategoryFilter("novel");
  expect(readCategoryFilter()).toBe("novel");
  saveCategoryFilter("");
  expect(window.localStorage.getItem(LIBRARY_CATEGORY_STORAGE_KEY)).toBeNull();
  window.localStorage.setItem(LIBRARY_CATEGORY_STORAGE_KEY, "fumetto");
  expect(readCategoryFilter()).toBe("");
  window.localStorage.setItem(LIBRARY_CATEGORY_STORAGE_KEY, "<script>");
  expect(readCategoryFilter()).toBe("");
});

it("keeps working when storage is blocked", () => {
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
    throw new Error("blocked");
  });
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("blocked");
  });
  expect(readCategoryFilter()).toBe("");
  expect(() => saveCategoryFilter("manga")).not.toThrow();
  vi.restoreAllMocks();
});
