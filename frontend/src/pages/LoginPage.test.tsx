import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import LoginPage from "./LoginPage";
import { restoreLocation } from "../returnLocation";

afterEach(cleanup);

it("keeps the local form beside OpenID Connect", () => {
  render(
    <LoginPage
      onAuthenticated={() => undefined}
      oidcLoginUrl="/api/auth/oidc/login"
    />,
  );
  expect(screen.getByLabelText("Username")).toBeTruthy();
  expect(screen.getByLabelText("Password")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Log In" })).toBeTruthy();
  expect(
    screen.getByRole("link", { name: "Sign in with OpenID Connect" }).getAttribute("href"),
  ).toBe("/api/auth/oidc/login");
});

it("hides the local form when local login is disabled", () => {
  render(
    <LoginPage
      onAuthenticated={() => undefined}
      oidcLoginUrl="/api/auth/oidc/login"
      localLoginEnabled={false}
    />,
  );
  expect(screen.queryByLabelText("Username")).toBeNull();
  expect(screen.queryByLabelText("Password")).toBeNull();
  expect(screen.queryByRole("button", { name: "Log In" })).toBeNull();
  expect(screen.queryByLabelText("Remember me")).toBeNull();
  const oidc = screen.getByRole("link", { name: "Sign in with OpenID Connect" });
  expect(oidc.getAttribute("href")).toBe("/api/auth/oidc/login");
});

it("remembers the open route when signing in with OpenID Connect", () => {
  window.sessionStorage.clear();
  window.history.replaceState(null, "", "/#/reader/book-1?page=12");
  render(
    <LoginPage
      onAuthenticated={() => undefined}
      oidcLoginUrl="/api/auth/oidc/login"
    />,
  );
  const link = screen.getByRole("link", { name: "Sign in with OpenID Connect" });
  link.addEventListener("click", (event) => event.preventDefault());
  fireEvent.click(link);
  window.history.replaceState(null, "", "/");
  expect(restoreLocation()).toBe(true);
  expect(window.location.hash).toBe("#/reader/book-1?page=12");
});
