// A workspace page is shown only once everything it asks for has arrived: from the moment it opens, the loading screen
// (src/components/States.jsx, PageLoader) stays until no request it started is still on its way and nothing on it is
// still loading, then the page appears whole. Loading happens once, as the page opens; later refreshes happen behind
// the page that is already shown.
const SETTLE_MS = 160; // quiet for this long after the last answer: a request that follows another has time to start
const LONGEST_MS = 12000; // a page that never settles is shown anyway

let opening = false;
let requests = 0;
let loaders = 0;
let timer = 0;
let longest = 0;
const listeners = new Set();

function emit() { listeners.forEach((listener) => listener()); }
function finish() {
  clearTimeout(timer);
  clearTimeout(longest);
  if (!opening) return;
  opening = false;
  emit();
}
function settle() {
  clearTimeout(timer);
  if (!opening || requests > 0 || loaders > 0) return;
  timer = setTimeout(() => { if (requests === 0 && loaders === 0) finish(); }, SETTLE_MS);
}

export function startOpening() {
  clearTimeout(longest);
  if (!opening) { opening = true; emit(); }
  longest = setTimeout(finish, LONGEST_MS);
  settle();
}

// Every request the app reads with (api(), GET) counts while a page is opening.
export function requestStarted() {
  if (!opening) return () => {};
  requests += 1;
  clearTimeout(timer);
  let done = false;
  return () => {
    if (done) return;
    done = true;
    requests = Math.max(0, requests - 1);
    settle();
  };
}

// A part of the page still waiting for its figures (<Loading />): a page opening waits for it, and one appearing later
// (a tab or a part opened by a tap) opens the loading screen again until it is ready.
export function loaderMounted() {
  loaders += 1;
  clearTimeout(timer);
  if (!opening) startOpening();
  return () => {
    loaders = Math.max(0, loaders - 1);
    settle();
  };
}

export function isOpening() { return opening; }
export function subscribe(listener) { listeners.add(listener); return () => listeners.delete(listener); }
export function resetPageLoad() { opening = false; requests = 0; loaders = 0; clearTimeout(timer); clearTimeout(longest); emit(); }
