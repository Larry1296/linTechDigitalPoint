import { useEffect, useState } from "react";

// The installed app's bar shows the page's name once the page's own big heading has scrolled up under it, the way phone
// apps do, so the name is never shown twice at the top. Pages load their heading after their data, so the page is
// watched for its first heading; a page with none leaves the bar showing the business.
export function useScrolledTitle(container, pathname, enabled) {
  const [state, setState] = useState({ title: "", hidden: false });
  useEffect(() => {
    const root = container.current;
    if (!enabled || !root) { setState({ title: "", hidden: false }); return undefined; }
    let frame = 0;
    const measure = () => {
      frame = 0;
      const heading = root.querySelector("h1");
      const bar = parseInt(getComputedStyle(document.documentElement).getPropertyValue("--workspace-topbar-height"), 10) || 60;
      const title = heading?.textContent.trim() || "";
      const hidden = Boolean(heading) && heading.getBoundingClientRect().bottom < bar;
      setState((old) => (old.title === title && old.hidden === hidden ? old : { title, hidden }));
    };
    const later = () => { if (!frame) frame = requestAnimationFrame(measure); };
    measure();
    const changes = new MutationObserver(later);
    changes.observe(root, { childList: true, subtree: true, characterData: true });
    window.addEventListener("scroll", later, { passive: true });
    window.addEventListener("resize", later);
    return () => {
      changes.disconnect();
      window.removeEventListener("scroll", later);
      window.removeEventListener("resize", later);
      cancelAnimationFrame(frame);
    };
  }, [container, pathname, enabled]);
  return state;
}
