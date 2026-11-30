import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { rememberLocation, restoreLocation } from "./returnLocation";

beforeEach(() => {
  window.sessionStorage.clear();
  window.history.replaceState(null, "", "/");
});
afterEach(() => vi.restoreAllMocks());

it("brings a deep link back after the page reopens without one", () => {
  rememberLocation("#/reader/book-1?page=12");
  expect(window.location.hash).toBe("");
  const changed = vi.fn();
  window.addEventListener("hashchange", changed);
  expect(restoreLocation()).toBe(true);
  window.removeEventListener("hashchange", changed);
  expect(window.location.hash).toBe("#/reader/book-1?page=12");
  expect(changed).toHaveBeenCalledTimes(1);
});

it("restores only once", () => {
  rememberLocation("#/series/abc");
  expect(restoreLocation()).toBe(true);
  window.history.replaceState(null, "", "/");
  expect(restoreLocation()).toBe(false);
});

it("does not overwrite a route the page already has", () => {
  rememberLocation("#/reader/book-1?page=12");
  window.history.replaceState(null, "", "/#/settings");
  expect(restoreLocation()).toBe(false);
  expect(window.location.hash).toBe("#/settings");
});

it("ignores the library root and anything that is not an in-app route", () => {
  rememberLocation("#/");
  rememberLocation("#");
  rememberLocation("");
  expect(restoreLocation()).toBe(false);
  for (const bad of ["#/x\"onmouseover=1", "#/<script>", "javascript:alert(1)", "https://example.com/#/a", `#/${"a".repeat(2000)}`]) {
    window.sessionStorage.clear();
    rememberLocation(bad);
    expect(window.sessionStorage.length).toBe(0);
  }
});

it("rejects a tampered stored value", () => {
  window.sessionStorage.setItem("tankarr:return-hash", "#/a\"><img src=x>");
  expect(restoreLocation()).toBe(false);
  expect(window.location.hash).toBe("");
});

it("keeps working when storage is blocked", () => {
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("blocked");
  });
  expect(() => rememberLocation("#/series/abc")).not.toThrow();
  vi.restoreAllMocks();
  expect(restoreLocation()).toBe(false);
});
