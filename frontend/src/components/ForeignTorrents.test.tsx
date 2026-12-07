import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api, libraryStore } from "../api";
import { AppContext } from "../components";
import type { ForeignTorrent, Manga, TorrentDownload } from "../types";
import ForeignTorrents from "./ForeignTorrents";

const torrent: ForeignTorrent = {
  info_hash: "c".repeat(40),
  name: "Example Series v03 (Digital)",
  size_bytes: 2048,
  progress: 0.5,
  state: "downloading",
  added_on: null,
  volume_hint: "3",
  chapter_hint: null,
};

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function mount(onAdopted = vi.fn(), notify = vi.fn()) {
  render(
    <AppContext.Provider value={{ health: null, notify, refreshJobs: vi.fn(), refreshHealth: vi.fn() }}>
      <ForeignTorrents onAdopted={onAdopted} />
    </AppContext.Provider>,
  );
  return { onAdopted, notify };
}

function library(series: Partial<Manga>[]) {
  vi.spyOn(libraryStore, "getSnapshot").mockReturnValue({
    data: series as Manga[],
    error: null,
    loading: false,
    updatedAt: Date.now(),
  });
  vi.spyOn(libraryStore, "revalidate").mockResolvedValue(undefined as never);
}

it("shows nothing when every torrent in the category is tracked", async () => {
  library([]);
  const listed = vi.spyOn(api, "foreignTorrents").mockResolvedValue([]);
  mount();
  await waitFor(() => expect(listed).toHaveBeenCalled());
  expect(screen.queryByText("Torrents added by hand")).toBeNull();
});

it("adopts a torrent into the series its name matches", async () => {
  library([
    { id: "other", title: "Other", preferred_language: "en" },
    { id: "example", title: "Example Series", preferred_language: "en" },
    { id: "italian", title: "Example Series Italia", preferred_language: "it" },
  ]);
  vi.spyOn(api, "foreignTorrents").mockResolvedValueOnce([torrent]).mockResolvedValue([]);
  const adopt = vi.spyOn(api, "adoptForeignTorrent").mockResolvedValue({} as TorrentDownload);
  const { onAdopted, notify } = mount();

  const select = await screen.findByLabelText(`Series for ${torrent.name}`);
  expect((select as HTMLSelectElement).value).toBe("example");
  expect(screen.queryByRole("option", { name: "Example Series Italia" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /Adopt/ }));

  await waitFor(() => expect(adopt).toHaveBeenCalledWith(torrent.info_hash, "example"));
  await waitFor(() => expect(onAdopted).toHaveBeenCalled());
  expect(notify).toHaveBeenCalledWith("success", "Torrent adopted: it now appears in the queue.");
  await waitFor(() => expect(screen.queryByText("Torrents added by hand")).toBeNull());
});
