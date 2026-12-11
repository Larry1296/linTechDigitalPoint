import { afterEach, expect, it, vi } from "vitest";
import { dismissSplashWhenReady } from "./splash";

afterEach(() => { vi.useRealTimers(); document.body.innerHTML = ""; });

it("keeps the opening screen while the first page is loading, then fades it out and removes it", () => {
  vi.useFakeTimers();
  vi.spyOn(performance, "now").mockReturnValue(5000);
  document.body.innerHTML = '<div id="root"><div class="loadingScreen"></div></div><div id="appSplash"></div>';
  dismissSplashWhenReady();
  vi.advanceTimersByTime(500);
  const splash = document.getElementById("appSplash");
  expect(splash).not.toHaveClass("splashOut");
  document.getElementById("root").innerHTML = "<main><h1>Dashboard</h1></main>";
  vi.advanceTimersByTime(100);
  expect(splash).toHaveClass("splashOut");
  vi.advanceTimersByTime(500);
  expect(document.getElementById("appSplash")).toBeNull();
});

it("does nothing where there is no opening screen (public pages)", () => {
  document.body.innerHTML = '<div id="root"></div>';
  expect(() => dismissSplashWhenReady()()).not.toThrow();
});
