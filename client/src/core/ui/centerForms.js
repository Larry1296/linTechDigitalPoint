// What a button opens is brought into view smoothly, wherever it opens on the page (2026-12-17, owner: "all actions
// visible … when I click the button it smoothly scrolls to where the form is"):
// - a form or card that opens (Add money, Check with CIC, Take money out…), its first field ready to type in;
// - the next step of a form already open (Compare, then what the difference was), which changes in place;
// - what an answer adds further down the same form (a charge, a reason), when it is off the screen.
// Only just after a click or Enter on the same page: typing, scrolling or opening another page ends it, and pop-up
// dialogs are already centred. A form can opt out with data-no-center on it or a container; a panel that is neither a
// form nor a .formCard opts in with data-opens.
const WINDOW_MS = 4000;   // a form whose details are fetched first still counts as opened by the click
const STEP_MS = 10000;    // the next step of a form often waits for the server
const SETTLED_MS = 700;   // a smooth scroll is over by then
const SKIP = "[role='dialog'], .swal2-container, .sessionLockBackdrop, [data-no-center]";
const PANEL = "form, .formCard, [data-opens]";
const FIELDS = "input:not([type='hidden']):not([disabled]):not([readonly]), select:not([disabled]), textarea:not([disabled]):not([readonly])";

const calm = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
const touch = () => window.matchMedia?.("(pointer: coarse)").matches;
const heading = (panel) => panel?.querySelector("h1, h2, h3, legend")?.textContent || "";
// The part of the screen not under the bar at the top or the tabs at the bottom.
function seen(node) {
  const box = node.getBoundingClientRect();
  const top = Number.parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0;
  return { box, above: box.top < top - 2, below: box.bottom > window.innerHeight };
}

function bring(node, block) {
  node.scrollIntoView({ behavior: calm() ? "auto" : "smooth", block });
}

// The panel in the middle of the screen, or from its top when it is too tall, and on a phone, where the keyboard takes
// the lower half. Returns where it was put.
export function center(panel, { focus = true } = {}) {
  if (typeof panel.scrollIntoView !== "function") return "";
  const block = touch() || panel.getBoundingClientRect().height > window.innerHeight * 0.75 ? "start" : "center";
  bring(panel, block);
  if (focus && !panel.contains(document.activeElement)) panel.querySelector(FIELDS)?.focus({ preventScroll: true });
  return block;
}

export function centerNewForms() {
  if (typeof MutationObserver === "undefined") return () => {};
  const none = { at: -Infinity, path: "", panel: null, heading: "" };
  let last = none;
  let check = 0;
  const forget = () => { last = none; clearTimeout(check); };
  const acted = (event) => {
    clearTimeout(check);
    if (event.type === "keydown" && !["Enter", " "].includes(event.key)) { last = none; return; }
    const panel = event.target?.closest?.(PANEL) || null;
    last = { at: performance.now(), path: window.location.pathname, panel, heading: heading(panel) };
  };
  const show = (panel) => {
    last = none;  // one panel per action
    requestAnimationFrame(() => {
      if (!panel.isConnected) return;
      const block = center(panel);
      // Something else on the page that loads or closes meanwhile can stop the scroll halfway: it is finished then.
      clearTimeout(check);
      check = setTimeout(() => {
        if (!panel.isConnected) return;
        const { above, below, box } = seen(panel);
        if (above || (below && box.top > window.innerHeight * 0.3)) bring(panel, block);
      }, SETTLED_MS);
    });
  };
  const observer = new MutationObserver((changes) => {
    const since = performance.now() - last.at;
    if (since > STEP_MS || window.location.pathname !== last.path) return;
    const added = changes.flatMap((change) => [...change.addedNodes]).filter((node) => node.nodeType === 1 && node.isConnected);
    if (since <= WINDOW_MS) {
      for (const node of added) {
        const panel = node.matches(PANEL) ? node : node.querySelector(PANEL);
        if (panel && !panel.closest(SKIP)) { show(panel); return; }
      }
    }
    const { panel } = last;
    if (!panel?.isConnected || panel.closest(SKIP)) return;
    if (heading(panel) !== last.heading) { show(panel); return; }
    const more = added.find((node) => panel.contains(node) && (node.matches(`${FIELDS}, [role='alert']`) || node.querySelector(`${FIELDS}, [role='alert']`)));
    if (!more || typeof more.scrollIntoView !== "function") return;
    last = none;
    requestAnimationFrame(() => {
      if (!more.isConnected) return;
      const { above, below } = seen(more);
      if (above || below) bring(more, "center");
    });
  });
  const listeners = [["pointerdown", acted], ["keydown", acted], ["wheel", forget], ["touchmove", forget]];
  for (const [name, run] of listeners) window.addEventListener(name, run, { capture: true, passive: true });
  observer.observe(document.body, { childList: true, subtree: true, characterData: true });
  return () => {
    observer.disconnect();
    clearTimeout(check);
    for (const [name, run] of listeners) window.removeEventListener(name, run, { capture: true });
  };
}
