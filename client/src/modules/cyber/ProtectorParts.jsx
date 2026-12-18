import { useState } from "react";
import { Smartphone } from "lucide-react";
import { PrivateImage } from "../../components/PrivateImage";
import { askForm } from "../../core/ui/alerts";
import { businessCurrency } from "../../core/organization/presentation";
import { FITS, recordDamaged, setFit, undoFit } from "./protectorsApi";

export const money = (value) => `${businessCurrency()} ${Number(value || 0).toLocaleString(undefined, { maximumFractionDigits: 2 })}`;
export const when = (value) => new Date(value).toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });

export const Fit = ({ status }) => <span className={`fitBadge fit-${status}`}>{FITS[status]}</span>;

export function Stock({ item }) {
  const left = Number(item.quantity);
  if (left <= 0) return <span className="stockLeft noStock">Out of stock</span>;
  return <span className={`stockLeft${item.low ? " low" : ""}`}>{left} left{item.low ? " (low)" : ""}</span>;
}

export const Photo = ({ item }) => (item.photo
  ? <PrivateImage className="protectorPhoto" src={item.photo} alt={`Photo of ${item.name}`} />
  : <span className="protectorPhoto empty" aria-hidden="true"><Smartphone size={26} /></span>);

// "Fits" and "Doesn't fit" after trying one on. The change is shown with Undo until the next one.
export function useFitTaps(reload) {
  const [last, setLast] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (action) => {
    setBusy(true);
    setError("");
    try { await action(); await reload(); } catch (err) { setError(err.message); } finally { setBusy(false); }
  };
  const tap = (protector, phone, fits) => run(async () => { const { change } = await setFit(protector, phone, fits); setLast(change); });
  const undo = (change) => run(async () => { await undoFit(change); setLast(null); });
  const notice = <>
    {last && <div className="fitSaved" role="status"><span><b>{last.phone}</b> · {last.code}: {FITS[last.new_status]}. Saved.</span>
      <button type="button" className="secondary" disabled={busy} onClick={() => void undo(last.id)}>Undo</button></div>}
    {error && <p className="formNotice formNoticeError" role="alert">{error}</p>}
  </>;
  return { tap, undo, busy, notice, clear: () => setLast(null) };
}

export const FitButtons = ({ status, phone, busy, onTap }) => (
  <div className="fitButtons">
    <button type="button" className="secondary fitYes" aria-pressed={status === "confirmed"} aria-label={`Fits ${phone}`} disabled={busy} onClick={() => onTap(true)}>Fits</button>
    <button type="button" className="secondary fitNo" aria-pressed={status === "does_not_fit"} aria-label={`Doesn't fit ${phone}`} disabled={busy} onClick={() => onTap(false)}>Doesn&apos;t fit</button>
  </div>
);

// Broken while fitting it: off the stock, not a sale.
export async function askDamaged(item) {
  const given = await askForm({ title: "Broken during fitting", text: `${item.code} ${item.name}. Stock goes down and no sale is recorded.`, confirmButtonText: "Take it off the stock",
    fields: [{ name: "quantity", label: "How many broke", type: "number", required: true, value: "1", min: "1", max: Number(item.quantity) }, { name: "note", label: "What happened", type: "text" }] });
  if (!given) return false;
  await recordDamaged(item.id, { quantity: Number(given.quantity), note: given.note, idempotency_key: crypto.randomUUID() });
  return true;
}
