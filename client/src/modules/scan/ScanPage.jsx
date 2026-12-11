import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../../core/api/client";
import { useAuth } from "../../core/auth/AuthContext";
import { businessCurrency } from "../../core/organization/presentation";
import { CameraScanner, beep } from "../../core/scanner/CameraScanner";
import { FormError, FormSuccess } from "../../components/forms/FormNotice";
import { ScanReceiveForm } from "../receiving/ScanReceiveForm";

const money = (value) => `${businessCurrency()} ${Number(value || 0).toLocaleString()}`;
const vibrate = (pattern) => { try { navigator.vibrate?.(pattern); } catch { /* not on this device */ } };

// Scan (2026-12-11, owner: work like a supermarket till). The camera stays open; each code read, typed or sent by a
// USB/Bluetooth scanner opens a sheet over it: an item the shop has shows its price and stock with Sell and Add stock;
// a code no item has opens the new-product form with the barcode fixed. While a sheet is open the camera is off, so
// one code is not read again; closing or saving the sheet brings it back for the next item.
export function ScanPage() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const can = (permission) => user?.permissions?.includes(permission);
  const sells = can("commerce.add_sale");
  const receives = can("inventory.add_stockreceipt");
  const [camera, setCamera] = useState(true);
  const [typed, setTyped] = useState("");
  const [code, setCode] = useState("");
  const [item, setItem] = useState(undefined);  // undefined while looking, null when no item has the code
  const [mode, setMode] = useState("show");      // show | sell | stock
  const [quantity, setQuantity] = useState("1");
  const [done, setDone] = useState("");
  const [error, setError] = useState("");
  const typedBox = useRef(null);
  const open = async (raw) => {
    const next = String(raw || "").trim();
    if (!next || code) return;
    setDone(""); setError(""); setItem(undefined); setMode("show"); setQuantity("1"); setCode(next);
    try {
      const data = await api(`/api/v1/inventory/scan/?barcode=${encodeURIComponent(next)}`);
      setItem(data.found || null);
      beep(Boolean(data.found)); vibrate(data.found ? 80 : [60, 60, 60]);
      if (!data.found && receives) setMode("stock");
    } catch (err) { setItem(null); setError(err.message); beep(false); }
  };
  const close = (message = "") => {
    setCode(""); setItem(undefined); setMode("show"); setDone(message);
    setTimeout(() => typedBox.current?.focus(), 0);
  };
  useEffect(() => { typedBox.current?.focus(); }, []);
  const sell = (event) => {
    event.preventDefault();
    const q = Number(quantity);
    if (!(q > 0)) { setError("Enter how many are sold."); return; }
    navigate("/admin/pos", { state: { sell: { code: item.barcode || code, quantity: q } } });
  };
  const sheetOpen = Boolean(code);
  return <section className="scanPage">
    <h1>Scan</h1>
    <p className="muted">Point the camera at a barcode or QR code, or use a USB or Bluetooth scanner. Each item opens on its own.</p>
    {done && <FormSuccess>{done}</FormSuccess>}
    <div className="scanCamera">
      {camera && !sheetOpen && <CameraScanner hint="Hold one item's barcode up to the camera at a time." onCode={(next) => void open(next)} onClose={() => setCamera(false)} />}
      {!camera && <button type="button" className="secondary" onClick={() => setCamera(true)}>Turn the camera on</button>}
    </div>
    <form className="scanTyped" onSubmit={(event) => { event.preventDefault(); const value = typed; setTyped(""); void open(value); }}>
      <label>Type barcode manually (a USB scanner types it here and presses Enter)
        <input ref={typedBox} value={typed} onChange={(e) => setTyped(e.target.value)} inputMode="numeric" autoComplete="off" disabled={sheetOpen} /></label>
      <button className="secondary" disabled={sheetOpen}>Look it up</button>
    </form>
    {sheetOpen && <div className="scanSheetBackdrop" onClick={(event) => { if (event.target === event.currentTarget && mode === "show") close(); }}>
      <div className="scanSheet" role="dialog" aria-modal="true" aria-label={item ? item.name : "Scanned code"}>
        {item === undefined && <p className="muted" role="status">Looking up {code}…</p>}
        {item && mode === "stock" ? <ScanReceiveForm barcode={code} lockBarcode onCancel={() => setMode("show")}
          onDone={(saved) => close(`${saved.quantity} × ${saved.item} added to stock.`)} /> : null}
        {item === null && mode === "stock" && <ScanReceiveForm barcode={code} lockBarcode onCancel={() => close()}
          onDone={(saved) => close(`New product ${saved.item} saved with ${saved.quantity} in stock.`)} />}
        {item === null && mode !== "stock" && <>
          <h2>Not in the shop yet</h2>
          <p>No item has the barcode <b>{code}</b>.</p>
          {!receives && <p className="muted">Ask the owner to add it as a product.</p>}
          <FormError title="Could not look it up." message={error} />
          <div className="actionRow">{receives && <button type="button" onClick={() => setMode("stock")}>Add it as a new product</button>}
            <button type="button" className="secondary" onClick={() => close()}>Scan the next item</button></div>
        </>}
        {item && mode !== "stock" && <>
          <h2>{item.name}{item.variant_name && item.variant_name !== "Standard" ? ` · ${item.variant_name}` : ""}</h2>
          <p className="scanSheetPrice">{money(item.selling_price)}</p>
          <p className="muted">{Number(item.available) > 0 ? `${Number(item.available).toLocaleString()} in stock` : "Out of stock"}{item.category ? ` · ${item.category}` : ""} · barcode {item.barcode || code}</p>
          {mode === "sell" ? <form onSubmit={sell} className="scanSell">
            <label>How many<input type="number" min="1" step="1" value={quantity} onChange={(e) => setQuantity(e.target.value)} autoFocus required /></label>
            <p className="muted">Total {money(Number(quantity || 0) * Number(item.selling_price))}. The till takes the payment and gives the receipt.</p>
            <div className="actionRow"><button>Sell at the till</button><button type="button" className="secondary" onClick={() => setMode("show")}>Back</button></div>
          </form> : <div className="actionRow">
            {sells && <button type="button" onClick={() => setMode("sell")} disabled={!(Number(item.available) > 0)}>Sell</button>}
            {receives && <button type="button" className="secondary" onClick={() => setMode("stock")}>Add stock</button>}
            <button type="button" className="secondary" onClick={() => close()}>Scan the next item</button>
          </div>}
          <FormError title="Could not do that." message={error} />
          {receives && <small className="muted"><Link to="/admin/products">Products</Link></small>}
        </>}
      </div>
    </div>}
  </section>;
}
