import Swal from "sweetalert2";
import { beginAction, outcomeOverlays, showOutcome } from "./outcome";

// Every pop-up dialog in the app is built from this one: it wears the app's own theme (light or dark, set by the
// --dialog-* colours in base.css) instead of SweetAlert's white box, and its buttons are the app's buttons.
// tone picks the confirm button's colour: "primary" (default), "danger", "warning" or "success".
const TONES = ["primary", "danger", "warning", "success"];
export const dialogClasses = (tone = "primary") => ({
  container: "appDialogBackdrop",
  popup: "appDialog",
  title: "appDialogTitle",
  htmlContainer: "appDialogText",
  actions: "appDialogActions",
  confirmButton: `appDialogButton appDialogConfirm tone-${TONES.includes(tone) ? tone : "primary"}`,
  denyButton: "appDialogButton appDialogConfirm tone-danger",
  cancelButton: "appDialogButton appDialogCancel",
  input: "appDialogInput",
  validationMessage: "appDialogProblem",
  loader: "appDialogLoader",
});
export const Dialog = Swal.mixin({ buttonsStyling: false, customClass: dialogClasses(), returnFocus: true });
export const dialog = ({ tone, customClass, ...options }) => Dialog.fire({ ...options, customClass: { ...dialogClasses(tone), ...customClass } });

// A confirmation whose button deletes or removes something (or one shown as an error) gets the red danger tone by
// itself, so every delete looks like one without each page asking. A page can still pass tone to choose.
export const destructive = (confirmButtonText, icon) => icon === "error" || /\b(delete|remove|erase|discard)\b/i.test(String(confirmButtonText ?? ""));

export async function confirmAction({
  title,
  text,
  confirmButtonText = "Confirm",
  cancelButtonText = "Cancel",
  icon = "warning",
  tone = destructive(confirmButtonText, icon) ? "danger" : "primary",
}) {
  const result = await dialog({
    tone,
    title,
    text,
    icon,
    showCancelButton: true,
    confirmButtonText,
    cancelButtonText,
    reverseButtons: true,
    focusCancel: true,
  });
  if (result.isConfirmed) beginAction();
  return result.isConfirmed;
}

export function showSuccess(title, text) {
  if (outcomeOverlays()) return showOutcome("success", title, text);
  return dialog({ title, text, icon: "success", confirmButtonText: "Done", tone: "success" });
}

export function showError(title, text) {
  if (outcomeOverlays()) return showOutcome("error", title, text);
  return dialog({ title, text, icon: "error", confirmButtonText: "Close" });
}

const escape = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

// A small form in a dialog. Resolves to {name: value} when confirmed, or null when cancelled. Each field is
// {name, label, type: "text" | "number" | "select", options: [[value, label]], required, placeholder, value, min, max}.
// Required fields and numbers are checked before the dialog closes, with the problem shown in the dialog itself.
export async function askForm({ title, text, fields, confirmButtonText = "Save", tone }) {
  const control = (field, id) => field.type === "select"
    ? `<select id="${id}" class="swal2-select appDialogInput">${field.options.map(([value, name]) => `<option value="${escape(value)}"${value === field.value ? " selected" : ""}>${escape(name)}</option>`).join("")}</select>`
    : field.type === "date"
    ? `<input id="${id}" class="swal2-input appDialogInput" type="date"${field.min ? ` min="${escape(field.min)}"` : ""} value="${escape(field.value)}">`
    : field.type === "password"
    ? `<input id="${id}" class="swal2-input appDialogInput" type="password" autocomplete="off" maxlength="240" placeholder="${escape(field.placeholder)}">`
    : `<input id="${id}" class="swal2-input appDialogInput" type="${field.type === "number" ? "number" : "text"}"${field.type === "number" ? ` step="0.01" min="${escape(field.min ?? "0.01")}"${field.max !== undefined ? ` max="${escape(field.max)}"` : ""} inputmode="decimal"` : ' maxlength="240"'} placeholder="${escape(field.placeholder)}" value="${escape(field.value)}">`;
  const html = `${text ? `<p>${escape(text)}</p>` : ""}${fields.map((field, index) =>
    `<label class="swalField appDialogLabel" for="swal-field-${index}">${escape(field.label)}${field.required ? "" : " (optional)"}</label>${control(field, `swal-field-${index}`)}`).join("")}`;
  const result = await dialog({
    tone, title, html, showCancelButton: true, confirmButtonText, cancelButtonText: "Cancel", reverseButtons: true, focusConfirm: false,
    didOpen: () => document.getElementById("swal-field-0")?.focus(),
    preConfirm: () => {
      const values = {};
      for (const [index, field] of fields.entries()) {
        const raw = String(document.getElementById(`swal-field-${index}`).value ?? "");
        const value = field.type === "password" ? raw : raw.trim(); // a password is used exactly as typed
        if (field.required && !value) return Swal.showValidationMessage(`Enter ${field.label.toLowerCase()}.`);
        if (field.type === "number" && value && !(Number(value) > 0)) return Swal.showValidationMessage(`${field.label} must be more than zero.`);
        if (field.type === "number" && value && field.max !== undefined && Number(value) > Number(field.max)) return Swal.showValidationMessage(`${field.label} cannot be more than ${field.max}.`);
        values[field.name] = value;
      }
      return values;
    },
  });
  if (result.isConfirmed) beginAction();
  return result.isConfirmed ? result.value : null;
}
