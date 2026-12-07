import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../api";
import { AppContext } from "../components";
import type { Manga, ReadOnlyGroup, ReadOnlyLibraryRoot, ReadOnlyScan } from "../types";
import ReadOnlyLibraries from "./ReadOnlyLibraries";

const root: ReadOnlyLibraryRoot = {
  id: "root-1", path: "/path/to/comics", label: "comics", created_at: "", available: true, writable: false, volumes: 0,
};

function group(key: string, mapping: ReadOnlyGroup["mapping"], extra: Partial<ReadOnlyGroup> = {}): ReadOnlyGroup {
  return {
    key, title: key, authors: [], mapping, suggested_manga_id: null, suggested_title: null, candidates: [],
    books: [{ path: `${key}/${key} v01.cbz`, kind: "archive", format: "zip", size: 10, images: 3, volume: "1", status: "new" }],
    duplicates: [], unresolved: [], ...extra,
  };
}

function preview(groups: ReadOnlyGroup[]): ReadOnlyScan {
  return {
    root, groups, unsupported: [{ path: "notes.epub", reason: "Unsupported format: .epub" }], missing: [],
    summary: { series: groups.length, volumes: groups.length, new: groups.length, registered: 0, duplicates: 0, unresolved: 0, ambiguous: 1, unsupported: 1, missing: 0 },
  };
}

beforeEach(() => {
  vi.spyOn(api, "readOnlyLibraries").mockResolvedValue({ roots: [root] });
  vi.spyOn(api, "readOnlyLibraryAdopt").mockResolvedValue({
    registered: 1, updated: 0, unchanged: 0, series: [], duplicates: [], unresolved: [], conflicts: [], errors: [],
  });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("adopts only explicitly mapped groups and never guesses between editions", async () => {
  const twins = group("Twins", "ambiguous", {
    candidates: [{ id: "edition-a", title: "Twins", language: "en" }, { id: "edition-b", title: "Twins", language: "en" }],
  });
  vi.spyOn(api, "readOnlyLibraryScan").mockResolvedValue(preview([group("Saga", "new"), twins]));
  const library = [{ id: "edition-a", title: "Twins", preferred_language: "en" }, { id: "edition-b", title: "Twins", preferred_language: "en" }] as Manga[];
  render(
    <AppContext.Provider value={{ health: null, notify: vi.fn(), refreshJobs: vi.fn(), refreshHealth: vi.fn() }}>
      <ReadOnlyLibraries library={library} />
    </AppContext.Provider>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "Scan" }));
  const targets = (await screen.findAllByRole("combobox", { name: "Target series" })) as HTMLSelectElement[];
  expect(targets.map((target) => target.value)).toEqual(["__new_local_series__", ""]);
  expect(screen.getByText("Several series match: choose one")).toBeTruthy();
  expect(screen.getByText("1 file not adopted")).toBeTruthy();

  // The ambiguous group starts unselected; selecting it without a series blocks adoption.
  const [, twinsBox] = screen.getAllByRole("checkbox") as HTMLInputElement[];
  expect(twinsBox.checked).toBe(false);
  fireEvent.click(twinsBox);
  const adopt = screen.getByRole("button", { name: "Adopt 2 selected" }) as HTMLButtonElement;
  expect(adopt.disabled).toBe(true);
  fireEvent.change(targets[1], { target: { value: "edition-b" } });
  expect(adopt.disabled).toBe(false);
  fireEvent.click(adopt);
  await waitFor(() => expect(api.readOnlyLibraryAdopt).toHaveBeenCalled());
  expect(vi.mocked(api.readOnlyLibraryAdopt).mock.calls[0]).toEqual([
    "root-1",
    [
      { key: "Saga", new_series: { title: "Saga", language: "en", authors: [] } },
      { key: "Twins", target_manga_id: "edition-b" },
    ],
  ]);
});
