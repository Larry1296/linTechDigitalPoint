import { afterEach, expect, it, vi } from "vitest";
import Swal from "sweetalert2";
import { askForm, confirmAction, destructive, dialogClasses, showError } from "./alerts";

afterEach(() => { vi.restoreAllMocks(); });

it("dresses every dialog in the app's theme classes, with the app's own buttons", () => {
  const classes = dialogClasses();
  expect(classes).toMatchObject({ container: "appDialogBackdrop", popup: "appDialog", cancelButton: "appDialogButton appDialogCancel" });
  expect(classes.confirmButton).toBe("appDialogButton appDialogConfirm tone-primary");
  expect(dialogClasses("danger").confirmButton).toContain("tone-danger");
  expect(dialogClasses("purple").confirmButton).toContain("tone-primary");
});

it("a confirmation shows themed, and an error-like one gets a red confirm button", async () => {
  const fire = vi.spyOn(Swal, "fire").mockResolvedValue({ isConfirmed: false });
  await confirmAction({ title: "Delete?", icon: "error" });
  expect(fire.mock.calls[0][0]).toMatchObject({ title: "Delete?", customClass: { popup: "appDialog" } });
  expect(fire.mock.calls[0][0].customClass.confirmButton).toContain("tone-danger");
});

it("errors and small forms use the themed dialog too", async () => {
  const fire = vi.spyOn(Swal, "fire").mockResolvedValue({ isConfirmed: false });
  await showError("Could not save", "Try again");
  await askForm({ title: "Amount", fields: [{ name: "a", label: "Amount", type: "number" }] });
  expect(fire.mock.calls.every(([options]) => options.customClass?.popup === "appDialog")).toBe(true);
  expect(fire.mock.calls[1][0].html).toContain("appDialogInput");
});

it("delete and remove confirmations are red by themselves; others stay the app colour", async () => {
  const fire = vi.spyOn(Swal, "fire").mockResolvedValue({ isConfirmed: false });
  for (const confirmButtonText of ["Delete product", "Remove", "Yes, delete for good", "Save rules"]) await confirmAction({ title: "?", confirmButtonText });
  expect(fire.mock.calls.map(([options]) => options.customClass.confirmButton.split(" ").pop())).toEqual(["tone-danger", "tone-danger", "tone-danger", "tone-primary"]);
  await confirmAction({ title: "?", confirmButtonText: "Delete", tone: "warning" });
  expect(fire.mock.calls[4][0].customClass.confirmButton).toContain("tone-warning");
  expect(destructive("Removed items list", "warning")).toBe(false);
});
