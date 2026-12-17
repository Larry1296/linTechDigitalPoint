import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { centerNewForms } from "./centerForms";

let stop;
const scrolled = vi.fn();
beforeEach(() => {
  document.body.innerHTML = "<main></main>";
  HTMLElement.prototype.scrollIntoView = scrolled;
  vi.spyOn(window, "requestAnimationFrame").mockImplementation((run) => { run(); return 0; });
  stop = centerNewForms();
});
afterEach(() => { stop(); scrolled.mockReset(); vi.restoreAllMocks(); });
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
const open = (html) => { document.querySelector("main").insertAdjacentHTML("beforeend", html); };

it("brings a form opened by a click to the middle of the screen, ready to type in", async () => {
  window.dispatchEvent(new Event("pointerdown"));
  open("<section><form><input type='hidden' name='id'><input name='amount'></form></section>");
  await settle();
  expect(scrolled).toHaveBeenCalledWith(expect.objectContaining({ block: "center" }));
  expect(document.activeElement).toBe(document.querySelector("input[name='amount']"));
});

it("leaves forms alone that appear without the person doing anything, or inside a dialog", async () => {
  open("<form><input name='a'></form>");
  await settle();
  window.dispatchEvent(new Event("pointerdown"));
  open("<div role='dialog'><form><input name='b'></form></div>");
  await settle();
  expect(scrolled).not.toHaveBeenCalled();
});

it("keeps the field the form focused itself", async () => {
  window.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter" }));
  open("<form><input name='first'><input name='second' id='second'></form>");
  document.getElementById("second").focus();
  await settle();
  expect(scrolled).toHaveBeenCalled();
  expect(document.activeElement.id).toBe("second");
});

it("brings a card that opens without a form into view", async () => {
  window.dispatchEvent(new Event("pointerdown"));
  open("<section class='formCard'><h2>Take money out</h2><input type='radio' name='account'></section>");
  await settle();
  expect(scrolled).toHaveBeenCalledTimes(1);
});

it("follows an open form to its next step, but not while someone types or scrolls away", async () => {
  open("<form><h2>Check with CIC</h2><button>Compare</button></form>");
  await settle();
  const form = document.querySelector("form");
  const press = () => form.querySelector("button").dispatchEvent(new Event("pointerdown", { bubbles: true }));
  press();
  form.querySelector("h2").textContent = "CIC and the app differ";
  await settle();
  expect(scrolled).toHaveBeenCalledTimes(1);
  press();
  window.dispatchEvent(new Event("wheel"));
  form.querySelector("h2").textContent = "Another step";
  await settle();
  press();
  window.dispatchEvent(new KeyboardEvent("keydown", { key: "5" }));
  form.querySelector("h2").textContent = "And another";
  await settle();
  expect(scrolled).toHaveBeenCalledTimes(1);
});

it("shows what an answer adds to a form only when it is off the screen", async () => {
  open("<form><h2>Take money out</h2><input type='radio'></form>");
  await settle();
  const form = document.querySelector("form");
  const add = async (bottom) => {
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue({ top: bottom - 40, bottom, height: 40 });
    form.querySelector("input").dispatchEvent(new Event("pointerdown", { bubbles: true }));
    form.insertAdjacentHTML("beforeend", "<label>Charge<input name='charge'></label>");
    await settle();
  };
  await add(window.innerHeight - 50);
  expect(scrolled).not.toHaveBeenCalled();
  await add(window.innerHeight + 200);
  expect(scrolled).toHaveBeenCalledTimes(1);
});
