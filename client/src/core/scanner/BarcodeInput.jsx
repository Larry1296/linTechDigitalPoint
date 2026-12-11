import { useState } from "react";
import { Camera } from "lucide-react";
import { CameraScanner, beep } from "./CameraScanner";

// A barcode box with a camera button (2026-12-11, owner: "the same way I read barcodes with the camera at the till, the
// barcode field when receiving or saving an item opens the camera to read the item's barcode"). The first code read
// fills the box, beeps and closes the camera; the code can still be typed or corrected by hand.
// Works inside a plain form (name, defaultValue) or controlled (value, onChange).
// ``onRead`` is told each code read by the camera, or typed and confirmed with Enter (as a USB scanner does), so the
// page can open the item's details.
export function BarcodeInput({ id, name, value, defaultValue = "", onChange, onRead, placeholder = "Type it or scan with the camera" }) {
  const [own, setOwn] = useState(defaultValue || "");
  const [camera, setCamera] = useState(false);
  const shown = value ?? own;
  const set = (next) => { setOwn(next); onChange?.(next); };
  return <span className="barcodeInput">
    <span className="barcodeInputRow">
      <input id={id} name={name} value={shown ?? ""} onChange={(e) => set(e.target.value)} placeholder={placeholder} autoComplete="off"
        onKeyDown={(e) => { if (onRead && e.key === "Enter" && e.currentTarget.value.trim()) { e.preventDefault(); onRead(e.currentTarget.value.trim()); } }} />
      <button type="button" className="secondary" aria-pressed={camera} onClick={() => setCamera(!camera)}>
        <Camera size={16} aria-hidden="true" /> {camera ? "Close camera" : "Scan"}
      </button>
    </span>
    {camera && <CameraScanner hint="Hold the item's barcode up to the camera." onClose={() => setCamera(false)}
      onCode={(code) => { beep(); set(code); setCamera(false); onRead?.(code); }} />}
  </span>;
}

// A "Scan item" button that opens the camera and hands each code read to onCode, to find the item by its barcode.
// The camera stays open for the next item when ``keepOpen``; otherwise it closes after the first read.
export function ScanItemButton({ onCode, keepOpen = false, label = "Scan item barcode" }) {
  const [camera, setCamera] = useState(false);
  return <>
    <button type="button" className="secondary scanItemButton" aria-pressed={camera} onClick={() => setCamera(!camera)}>
      <Camera size={16} aria-hidden="true" /> {camera ? "Close camera" : label}
    </button>
    {camera && <CameraScanner hint="Hold the item's barcode up to the camera." onClose={() => setCamera(false)}
      onCode={(code) => { if (!keepOpen) setCamera(false); onCode(code); }} />}
  </>;
}
