// The opening screen (index.html, #appSplash) leaves once the first page is ready: the app has drawn its page and
// nothing is still loading (no beating heart, src/components/States.jsx). It stays until its opening has played (counted
// from when the app started opening, so it adds no wait to a slow start) and fades out instead of vanishing.
const SHOWN_AT_LEAST = 1100;

export function dismissSplashWhenReady(doc = document) {
  const splash = doc.getElementById("appSplash");
  if (!splash) return () => {};
  let timer = 0;
  const ready = () => {
    const root = doc.getElementById("root");
    return Boolean(root?.firstElementChild) && !root.querySelector(".pageText") && !doc.querySelector(".loadingScreen");
  };
  const check = () => {
    if (!splash.isConnected) return;
    if (ready() && performance.now() >= SHOWN_AT_LEAST) {
      splash.classList.add("splashOut");
      timer = setTimeout(() => splash.remove(), 450);
      return;
    }
    timer = setTimeout(check, 80);
  };
  check();
  return () => clearTimeout(timer);
}
