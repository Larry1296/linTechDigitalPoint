import { useEffect, useRef, useState } from "react";

const WIDTH = 360; // twice as wide as shown, so a heading can be read

function Page({ number, pictures, on, disabled, onToggle }) {
  const canvas = useRef(null);
  // Only pages scrolled to are drawn: a long PDF would fill the computer's memory.
  useEffect(() => {
    if (!pictures || typeof IntersectionObserver === "undefined") return undefined;
    const near = new IntersectionObserver(([seen]) => {
      if (!seen.isIntersecting) return;
      near.disconnect();
      void pictures.draw(number, canvas.current, WIDTH).catch(() => {});
    }, { rootMargin: "300px" });
    near.observe(canvas.current);
    return () => near.disconnect();
  }, [number, pictures]);
  return (
    <li><button type="button" aria-pressed={on} aria-label={`Page ${number}`} disabled={disabled} onClick={() => onToggle(number)}>
      <canvas ref={canvas} /><span>{on ? "✓ " : ""}{number}</span>
    </button></li>
  );
}

// The pages of one PDF as pictures; pressing one takes it or leaves it out.
export function PdfPages({ file, password, count, chosen, disabled, onToggle }) {
  const [pictures, setPictures] = useState(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    let opened;
    void import("./pdfPictures").then(({ openPictures }) => openPictures(file, password)).then((now) => {
      opened = now;
      if (live) setPictures(now); else now.close();
    }).catch(() => { if (live) setFailed(true); });
    return () => { live = false; opened?.close(); };
  }, [file, password]);
  return <>
    {failed && <p className="muted">The pages cannot be shown as pictures, but they can still be chosen by number.</p>}
    <ul className="pdfPages">{Array.from({ length: count }, (_, n) => (
      <Page key={n} number={n + 1} pictures={pictures} on={chosen.includes(n + 1)} disabled={disabled} onToggle={onToggle} />))}</ul>
  </>;
}
