import { expect, it } from "vitest";
import { localEditionLabel } from "./localEdition";

it("shows only what is known of a recorded edition", () => {
  expect(localEditionLabel({
    language: "fr", title: "Le Titre", publisher: "Éditeur", volumes: 3, status: "completed", source: "manual",
  })).toBe("Edition in French: Le Titre · Éditeur · 3 volumes · Ended");
  expect(localEditionLabel({ language: "fr", title: "Le Titre", source: "manual" })).toBe("Edition in French: Le Titre");
  expect(localEditionLabel({ language: "fr", title: "Le Titre", publisher: "Éditeur", status: "announced", source: "manual" }))
    .toBe("Edition in French: Le Titre · Éditeur · Announced");
});

it("does not call a catalogue title an edition", () => {
  expect(localEditionLabel({ language: "fr", title: "Le Titre", source: "catalogue" })).toBe("Title in French: Le Titre");
  expect(localEditionLabel(null)).toBeNull();
});
