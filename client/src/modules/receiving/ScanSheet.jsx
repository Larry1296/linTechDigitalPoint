import { useEffect } from "react";
import { ScanReceiveForm } from "./ScanReceiveForm";

// A scanned item's details in a popup over the page (2026-12-11, owner: "when scanning a barcode... there is no popup to
// confirm all the product details"): a bottom sheet on phones, a dialog on wide screens, so it is seen wherever the
// page was scrolled. The form inside is ScanReceiveForm: the item filled in, or a new product with suggestions.
export function ScanSheet({ barcode, onClose, ...form }) {
  useEffect(() => {
    const before = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const key = (event) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", key);
    return () => { document.body.style.overflow = before; window.removeEventListener("keydown", key); };
  }, [onClose]);
  return <div className="scanSheetBackdrop">
    <div className="scanSheet" role="dialog" aria-modal="true" aria-label="Item details">
      <ScanReceiveForm key={barcode} barcode={barcode} onCancel={onClose} {...form} />
    </div>
  </div>;
}
