// The private page on the screen (M-Pesa or investments) and whether it is open now: { page, open }, or null when none
// is on the screen. A closed page stays as it was behind its PIN, so what it was reading waits for the PIN instead of
// failing and replacing the page with an error.
let gate = null;
const CHANGED = "private-gate";

export function setPrivateGate(next) { gate = next; window.dispatchEvent(new Event(CHANGED)); }
export const keptBehindPin = (page) => Boolean(page) && gate?.page === page;

// Resolves true once the page opens again, or false when it is left instead.
export function waitForPin(page, signal) {
  return new Promise((resolve, reject) => {
    const done = () => { window.removeEventListener(CHANGED, changed); signal?.removeEventListener("abort", aborted); };
    const changed = () => {
      if (gate?.page === page && !gate.open) return;
      done();
      resolve(gate?.page === page);
    };
    const aborted = () => { done(); reject(new DOMException("Request aborted", "AbortError")); };
    if (signal?.aborted) { aborted(); return; }
    window.addEventListener(CHANGED, changed);
    signal?.addEventListener("abort", aborted, { once: true });
  });
}
