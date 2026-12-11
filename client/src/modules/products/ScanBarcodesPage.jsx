import { useState } from "react";
import { Link } from "react-router-dom";
import { Camera } from "lucide-react";
import { api } from "../../core/api/client";
import { CameraScanner, beep } from "../../core/scanner/CameraScanner";
import { matchesCode } from "../../core/scanner/codes";
import { confirmAction } from "../../core/ui/alerts";
import { FormError, FormSuccess } from "../../components/forms/FormNotice";
import { ProductSearch } from "../storefront/components/ProductSearch";

const firstOf = (value) => [].concat(value ?? [])[0];
const named = (row) => (row.variant_name && row.variant_name !== "Standard" ? `${row.product_name} · ${row.variant_name}` : row.product_name);
// The shop's own label code (21 + product number + check digit, see apps/catalog/barcodes.py), not the maker's.
const shopOwn = (code) => /^21\d{11}$/.test(String(code || ""));

// The barcodes on items already in the shop, saved one by one (2026-12-11, owner: "a way to scan barcodes of the items
// I have already"). The camera stays open: each item's barcode is read, and a code no item has yet asks which item it
// is; once picked it is saved on that item, so the till and receiving find it by its barcode from then on.
export function ScanBarcodesPage() {
  const [camera, setCamera] = useState(true);
  const [code, setCode] = useState("");
  const [typed, setTyped] = useState("");
  const [query, setQuery] = useState("");
  const [known, setKnown] = useState(null);
  const [saved, setSaved] = useState([]);
  const [error, setError] = useState("");
  const read = async (raw) => {
    const next = String(raw || "").trim();
    if (!next || next === code) return;
    setError(""); setKnown(null); setCode(""); setQuery("");
    try {
      const rows = await api(`/api/v1/inventory/variants/search/?q=${encodeURIComponent(next)}`);
      const found = (rows || []).find((row) => matchesCode(row, next));
      if (found) { beep(); setKnown({ code: next, row: found }); return; }
      beep(false);
      setCode(next);
    } catch (err) { setError(err.message); }
  };
  const link = async (row, replace = false) => {
    setError("");
    try {
      await api(`/api/v1/catalog/barcodes/link/${row.id}/`, { method: "POST", body: JSON.stringify({ barcode: code, replace }) });
      beep();
      setSaved((old) => [{ code, name: named(row) }, ...old]);
      setCode(""); setQuery("");
    } catch (err) {
      if (firstOf(err.data?.code) === "has_barcode" && !replace) {
        const current = firstOf(err.data.current);
        if (await confirmAction({
          title: `${named(row)} already has a barcode`,
          text: shopOwn(current)
            ? `It has the shop's own label code ${current}. Use the maker's barcode ${code} instead? Labels already printed for it will stop working.`
            : `Its barcode is ${current}. Use ${code} instead? The old barcode will no longer find it.`,
          confirmButtonText: "Use the new barcode" })) await link(row, true);
        return;
      }
      setError(firstOf(err.data?.barcode) || err.message);
    }
  };
  return <>
    <h1>Scan barcodes of my items</h1>
    <p>Hold each item's barcode up to the camera. A barcode not saved yet asks which item it is: pick it and the barcode is
      saved on it, so the till and Receive stock find the item by scanning. Items with no barcode of their own can get the
      shop's labels from <Link to="/admin/products/barcodes">Barcode labels</Link>.</p>
    <div className="actionRow">
      <button type="button" className="secondary" aria-pressed={camera} onClick={() => setCamera(!camera)}>
        <Camera size={16} aria-hidden="true" /> {camera ? "Close camera" : "Open camera"}</button>
    </div>
    {camera && <CameraScanner hint="Hold one item's barcode up to the camera at a time." onCode={(next) => void read(next)} />}
    <form className="scanTyped" onSubmit={(event) => { event.preventDefault(); void read(typed); setTyped(""); }}>
      <label>Or type the barcode (a USB scanner types it here)
        <input value={typed} onChange={(event) => setTyped(event.target.value)} inputMode="numeric" autoComplete="off" /></label>
      <button className="secondary">Look it up</button>
    </form>
    {known && <FormSuccess>{known.code} is already saved on <b>{named(known.row)}</b>. Scan the next item.</FormSuccess>}
    {code && <section className="formCard" aria-label="Which item has this barcode">
      <h2>Which item has the barcode {code}?</h2>
      <ProductSearch value={query} onChange={setQuery} endpoint="/api/v1/inventory/variants/search/" minLength={1} limit={20}
        label="Item with this barcode" onSelect={(row) => void link(row)} placeholder="Type the item's name"
        renderResult={(row) => <span>{named(row)} · {row.sku}{row.barcode ? ` · barcode ${row.barcode}` : " · no barcode yet"}</span>} />
      <div className="actionRow"><button type="button" className="secondary" onClick={() => setCode("")}>Skip this barcode</button></div>
    </section>}
    <FormError title="Could not save the barcode." message={error} />
    {saved.length > 0 && <section aria-label="Saved just now">
      <h2>Saved just now ({saved.length})</h2>
      <ul>{saved.map((row) => <li key={row.code}><b>{row.name}</b> · {row.code}</li>)}</ul>
    </section>}
  </>;
}
