import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { AppActionsContext } from "../components";
import type { Manga } from "../types";
import LibraryPage from "./LibraryPage";

const series = (id: string, title: string, language: string) =>
  ({
    id,
    title,
    provider: "catalogue",
    source_name: null,
    cover_url: null,
    preferred_language: language,
    monitor_mode: "all",
    authors: [],
    created_at: "2026-01-01T00:00:00Z",
    chapters: [],
    metadata: null,
    status: "unknown",
    downloaded_count: 0,
    missing_count: 0,
  }) as unknown as Manga;

const rows = [
  series("a", "Alpha story", "en"),
  series("b", "Beta story", "it"),
  series("c", "Gamma story", "en"),
];

vi.mock("../useLibrary", () => ({
  useLibrary: () => ({ data: rows, loading: false, error: null, refresh: vi.fn().mockResolvedValue(undefined) }),
}));

beforeEach(() => window.localStorage.clear());
afterEach(cleanup);

const titles = () => Array.from(document.querySelectorAll(".poster-title")).map((node) => node.textContent);

const renderPage = () =>
  render(
    <AppActionsContext.Provider value={{ notify: vi.fn(), refreshJobs: vi.fn(), refreshHealth: vi.fn() }}>
      <LibraryPage />
    </AppActionsContext.Provider>,
  );

it("filters the library by language and combines with the text filter", () => {
  renderPage();
  const language = screen.getByRole("combobox", { name: "Filter library by language" });
  expect(titles()).toEqual(["Alpha story", "Beta story", "Gamma story"]);
  expect(screen.getByRole("option", { name: "English (2)" })).toBeTruthy();
  expect(screen.getByRole("option", { name: "Italiano (1)" })).toBeTruthy();

  fireEvent.change(language, { target: { value: "en" } });
  expect(titles()).toEqual(["Alpha story", "Gamma story"]);

  fireEvent.change(screen.getByPlaceholderText("Filter library…"), { target: { value: "gamma" } });
  expect(titles()).toEqual(["Gamma story"]);

  fireEvent.change(language, { target: { value: "it" } });
  expect(titles()).toEqual([]);
  expect(screen.getByText("No series match the filter")).toBeTruthy();

  fireEvent.change(language, { target: { value: "" } });
  expect(titles()).toEqual(["Gamma story"]);
});

it("remembers the chosen language between visits", () => {
  window.localStorage.setItem("tankarr.library.language.v1", "it");
  renderPage();
  expect(titles()).toEqual(["Beta story"]);
  expect((screen.getByRole("combobox", { name: "Filter library by language" }) as HTMLSelectElement).value).toBe("it");
});
