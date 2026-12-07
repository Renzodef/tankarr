import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../api";
import { AppContext } from "../components";
import type { SettingsPayload } from "../types";
import SettingsPage from "./SettingsPage";

function settingsFor(mode: string): SettingsPayload {
  const view = (value: string) => ({ value, source: "default", editable: true }) as unknown as SettingsPayload[string];
  return {
    suwayomi_enabled: view("true"),
    suwayomi_mode: view(mode),
    suwayomi_url: view("http://suwayomi:4567"),
    suwayomi_extension_store: view(""),
    search_languages: view("en"),
  };
}

beforeEach(() => {
  window.history.replaceState(null, "", "#/settings?tab=sources");
  vi.spyOn(api, "apiKey").mockResolvedValue({ api_key: null } as never);
  vi.spyOn(api, "testDownloadProvider").mockResolvedValue({ ok: true, provider: "suwayomi", label: "Suwayomi" });
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it.each(["external", "managed"])(
  "Test & load sources in %s mode sends only settings the connection test accepts",
  async (mode) => {
    vi.spyOn(api, "getSettings").mockResolvedValue(settingsFor(mode));
    render(
      <AppContext.Provider value={{ health: null, notify: vi.fn(), refreshHealth: vi.fn(), refreshJobs: vi.fn() }}>
        <SettingsPage />
      </AppContext.Provider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Test & load sources" }));
    await waitFor(() => expect(api.testDownloadProvider).toHaveBeenCalledTimes(1));
    const [provider, changes] = vi.mocked(api.testDownloadProvider).mock.calls[0];
    expect(provider).toBe("suwayomi");
    expect(changes.suwayomi_mode).toBe(mode);
    expect(changes).not.toHaveProperty("suwayomi_extension_store");
  },
);
