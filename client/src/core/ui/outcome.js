import Swal from "sweetalert2";

// Every save ends in an overlay: success or error. After a success the form that was submitted is reset
// for the next entry; after an error its fields are kept so only the mistake needs fixing.
//
// A save is a changing request (POST, PATCH, …) made within a minute of submitting a form or confirming a dialog.
// When all of them have finished without an error, the success overlay shows: the page's own success message if it
// shows one (FormSuccess, showSuccess), otherwise a plain "Saved". Errors come from the request, FormError or showError.
//
// Once a staff page's form has saved, the page goes back to its own main view: an item, record or form opened inside
// it (a record's own address, or one picked through the address's ?…) closes, and the page shows from its top. It
// never jumps to whatever page was open before, which may be a different part of the business. Screens where many
// entries are made one after another stay as they are (STAY), as does a form in a dialog (closing the dialog is its
// close) or one marked data-stay; a page that has already moved on by itself is left where it went.

let enabled = true;
let pending = null; // { form: HTMLFormElement | null, at: time, where: the page's address when submitted }
let inflight = 0;
let failed = false;
let timer;
const WINDOW = 60000;
const SETTLE = 700; // time for the page to show its own success message first

export const outcomeOverlays = () => enabled;
export function setOutcomeOverlays(on) { enabled = on; pending = null; inflight = 0; failed = false; clearTimeout(timer); }

// The till, the M-Pesa agency, the stock count, a chama's payments, the cyber job queue and the to-buy list take entry after entry.
const STAY = [/^\/admin\/pos\b/, /^\/admin\/to-buy\b/, /^\/admin\/mpesa\b/, /^\/admin\/stock-check\b/, /^\/admin\/chama\/\d+/, /^\/admin\/cyber\/jobs\b/];
const address = () => (typeof window === "undefined" ? "" : window.location.pathname + window.location.search);

// The router's navigate, set by the staff layout, so the page changes without reloading the app.
let go = null;
export function setOutcomeNavigate(navigate) { go = navigate; }

// A page's main view: its address without the ?… that opened something in it, and without a record's own number
// (/admin/receipts/12 → /admin/receipts, /admin/rooms/stays/5 → /admin/rooms).
export function pageRoot(path) {
  const parts = path.split("?")[0].replace(/\/+$/, "").split("/");
  while (parts.length > 3 && /^\d+$/.test(parts[parts.length - 1])) parts.pop();
  if (parts[parts.length - 1] === "stays") parts.pop();
  return parts.join("/");
}

export function goToPageRoot(form, where) {
  if (!form || form.closest("[data-stay], [role='dialog'], dialog")) return false;
  const path = window.location.pathname;
  if (address() !== where || !path.startsWith("/admin/") || STAY.some((stay) => stay.test(path))) return false;
  const root = pageRoot(path);
  if (root !== address()) {
    if (go) go(root); else window.history.pushState({}, "", root);
  }
  window.scrollTo?.({ top: 0, behavior: "smooth" });
  return true;
}

const live = () => pending && Date.now() - pending.at < WINDOW;
const heading = (form) => form?.querySelector("h1, h2, h3, legend")?.textContent?.trim() || form?.getAttribute("aria-label") || "";

function start(form) {
  pending = { form, at: Date.now(), where: address(), title: heading(form) };
  inflight = 0;
  failed = false;
  clearTimeout(timer);
}

if (typeof document !== "undefined") {
  document.addEventListener("submit", (event) => { if (event.target instanceof HTMLFormElement) start(event.target); }, true);
}

// A confirmed dialog (confirmAction, askForm) also starts a save, keeping the form if one was just submitted.
export function beginAction() {
  if (live()) pending.at = Date.now();
  else start(null);
}

// A card in the middle of the screen in the page's own theme, with the page blurred behind it (styles: .outcomeOverlay).
// A success confirms what was just done and closes by itself; an error waits to be read and closed.
function overlay(icon, title, text) {
  const error = icon === "error";
  // A question already on screen (a confirmation being answered) is never swapped for a success note: only one
  // dialog shows at a time, and a save that finished a moment earlier would otherwise close the question.
  if (!error && Swal.isVisible() && !Swal.getPopup()?.classList.contains("outcomeCard")) return Promise.resolve();
  return Swal.fire({ icon, title, text, buttonsStyling: false, returnFocus: true,
    ...(error ? { confirmButtonText: "Close" } : { showConfirmButton: false, timer: 1600, timerProgressBar: true }),
    customClass: { container: "outcomeOverlay", popup: `outcomeCard ${error ? "outcomeError" : "outcomeSuccess"}`, confirmButton: "outcomeButton" } });
}

async function succeed(title, text) {
  const { form, where, title: step } = pending;
  pending = null;
  clearTimeout(timer);
  await overlay("success", title, text);
  // A form that has moved on to its next step is still being filled in: it keeps its fields and its place on the screen.
  if (form?.isConnected && heading(form) === step) {
    form.reset();
    form.dispatchEvent(new Event("outcome-reset"));
    goToPageRoot(form, where);
  }
}

// Called by api(): true when this request is part of a save.
export function mutationStarted(path) {
  if (!enabled || !live()) return false;
  if (path.startsWith("/api/v1/auth/")) { pending = null; return false; } // signing in or unlocking is not a save
  inflight += 1;
  clearTimeout(timer);
  return true;
}

export function mutationFinished(ok, message) {
  inflight = Math.max(0, inflight - 1);
  if (!ok) {
    failed = true;
    pending = null;
    clearTimeout(timer);
    void overlay("error", "Could not save", message);
    return;
  }
  if (inflight === 0 && !failed) {
    clearTimeout(timer);
    timer = setTimeout(() => { if (live() && inflight === 0) void succeed("Saved", heading(pending.form)); }, SETTLE);
  }
}

// The page's own messages: shown full screen, and a success one stands in for the plain "Saved".
export function showOutcome(kind, title, text) {
  if (!enabled) return Promise.resolve();
  if (kind === "error") {
    pending = null;
    clearTimeout(timer);
    return overlay("error", title, text);
  }
  if (live()) return succeed(title, text);
  return overlay("success", title, text);
}
