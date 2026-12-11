import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { ProductSearch } from "../storefront/components/ProductSearch";
import { api } from "../../core/api/client";
import { FormError, FormSuccess } from "../../components/forms/FormNotice";
import { confirmAction } from "../../core/ui/alerts";
import "../platform/platform.css";
import { SupplierPicker } from "./SupplierPicker";
import { ScanItemButton } from "../../core/scanner/BarcodeInput";
import { beep } from "../../core/scanner/CameraScanner";
import { ScanReceiveForm } from "./ScanReceiveForm";
import { NEW_RECEIPT_COSTS, ReceiptCostFields, ReceiptDocumentFields, receiptCostsPayload, receiptCostsProblem } from "./ReceiptCosts";

const SOURCES = [
  { id: "OPENING", label: "Stock I already have", hint: "Items already in the shop. Not a purchase: nothing is owed or paid." },
  { id: "PURCHASE", label: "Bought from a supplier", hint: "A new delivery or purchase, paid now or owed to the supplier." },
];

// Purchases are the everyday case; stock already in the shop is chosen on purpose or opened from its own menu link.
const PAID = { CASH: "paid now in cash", MPESA: "paid now by M-Pesa", BANK: "paid now by bank" };

export function QuickReceivePage({ defaultSource = "PURCHASE" }) {
  const [source, setSource] = useState(defaultSource);
  // Opened from a product page (?variant=): the item, supplier, buying price, payment and compartment repeat its last
  // delivery, so only the quantity is asked. "Change" shows the fields to correct any of them.
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const variantId = params.get("variant");
  const [prefilled, setPrefilled] = useState(null), [editing, setEditing] = useState(false), [shelf, setShelf] = useState(null);
  const quantityBox = useRef(null);
  const [query, setQuery] = useState(''), [item, setItem] = useState(null);
  const [busy, setBusy] = useState(false), [error, setError] = useState(''), [receipt, setReceipt] = useState(null);
  const [key, setKey] = useState(() => crypto.randomUUID());
  const [details, setDetails] = useState({ ...NEW_RECEIPT_COSTS, supplier_name: "", external_reference: "" });
  const [quantity, setQuantity] = useState(""), [cost, setCost] = useState("");
  const opening = source === "OPENING";
  // Fill everything a new delivery repeats from the item's last one. From a product page the item came in the link;
  // otherwise it was just picked by name, so after receiving the screen starts again for the next item.
  const loadDefaults = (id, picked, isLive = () => true) =>
    api(`/api/v1/inventory/variants/${id}/receive-defaults/`).then((data) => {
      if (!isLive()) return;
      const packOf = Math.max(1, Number(data.item.pack_size || 1));
      setItem(data.item); setQuery(data.item.product_name); setShelf(data.shelf);
      // What was typed while the item's last delivery was loading is kept: it arrives a moment after the item is picked.
      if (data.unit_cost != null) setCost((old) => (old === "" ? String(Math.round(Number(data.unit_cost) / packOf * 100) / 100) : old));
      setDetails((old) => ({ ...old, supplier_name: old.supplier_name || data.supplier_name || "", document_status: data.document_status || "NO_DOCUMENT",
        payment_method: data.payment_method || "" }));
      setPrefilled(picked ? { ...data, root_category_id: null, picked: true } : data); setEditing(false);
      setTimeout(() => quantityBox.current?.focus(), 0);
    // A lookup that fails for an item picked by name leaves its fields to fill in by hand.
    }).catch((e) => { if (isLive() && !picked) setError(e.message); });
  useEffect(() => {
    if (!variantId) return undefined;
    let live = true;
    loadDefaults(variantId, false, () => live);
    return () => { live = false; };
  }, [variantId]);
  const startOver = () => {
    setItem(null); setQuery(""); setCost(""); setShelf(null); setPrefilled(null); setEditing(false);
    setDetails({ ...NEW_RECEIPT_COSTS, supplier_name: "", external_reference: "" });
  };
  const pick = (value) => {
    setItem(value); setQuery(value.product_name); setError("");
    // A newly picked item starts with its own buying price and supplier, not the last item's.
    setCost(""); setDetails((old) => ({ ...old, supplier_name: "" }));
    // Opening stock asks only the count, so only its known buying price is filled in.
    if (opening) {
      api(`/api/v1/inventory/variants/${value.id}/receive-defaults/`).then((data) => {
        const packOf = Math.max(1, Number(data.item.pack_size || 1));
        // Kept only if nothing was typed meanwhile.
        if (data.unit_cost != null) setCost((old) => (old === "" ? String(Math.round(Number(data.unit_cost) / packOf * 100) / 100) : old));
        setTimeout(() => quantityBox.current?.focus(), 0);
      }).catch(() => {});
    } else loadDefaults(value.id, true);
  };
  // The item's barcode read with the camera or typed (2026-12-11, owner): its details open in one form, filled in
  // for an item the shop has, or a new product with suggestions, and saving receives it (see ScanReceiveForm).
  const [scanCode, setScanCode] = useState("");
  const [typedCode, setTypedCode] = useState("");
  const scanned = (code) => { beep(); setError(""); setReceipt(null); setScanCode(code); };
  // This screen always ADDS to what is recorded; it never replaces the count. Say so when the item already has stock.
  const already = item ? Number(item.available || 0) : 0;
  // An item sold in packs (paper 2 sheets for 5) is counted here in pieces and kept as packs.
  const size = Math.max(1, Number(item?.pack_size || 1));
  const piece = size > 1 ? `${(item.piece_name || "piece").replace(/s$/i, "")}s` : "";
  const packs = size > 1 ? Math.round(Number(quantity || 0) / size * 1000) / 1000 : Number(quantity || 0);
  const packCost = size > 1 && cost !== "" ? String(Math.round(Number(cost) * size * 100) / 100) : cost;
  const goodsTotal = packs * Number(packCost || 0);
  // A repeated payment pays for this delivery in full unless the amount is changed by hand.
  const sendDetails = prefilled && !editing && details.payment_method ? { ...details, payment_amount: String(goodsTotal) } : details;
  const submit = async event => {
    event.preventDefault(); if (!item || busy) return;
    const problem = !(Number(quantity) > 0) ? "Enter how many you have." : opening ? (cost !== "" && Number(cost) < 0 ? "The buying price cannot be negative." : "")
      : receiptCostsProblem(sendDetails) || (!(Number(cost) > 0) ? "Enter the buying price for one unit." : "");
    if (problem) { setError(problem); return; }
    if (opening && already > 0 && !(await confirmAction({
      title: `Add ${packs} more?`,
      text: `The system already has ${already} of ${item.product_name}. This will make it ${already + packs}. `
        + "If you only want to correct the count, cancel and use Adjust stock instead.",
      confirmButtonText: `Yes, add ${packs} more`,
    }))) return;
    setBusy(true); setError(''); setReceipt(null);
    // Opening stock with no known buying price is kept without a value ("cost pending") until the price is added.
    const unknownCost = opening && !(Number(cost) > 0);
    const placements = shelf && !opening ? [{ shelf_id: shelf.id, quantity: String(packs) }] : [];
    const line = { variant_id: item.id, received_quantity: String(packs), placements, ...(unknownCost ? { uncosted: true } : { unit_cost: packCost }) };
    try {
      const body = opening ? { document_status: "OPENING_BALANCE", idempotency_key: key, notes: "Stock already in the shop", lines: [line] }
        : { ...receiptCostsPayload(sendDetails), idempotency_key: key, lines: [line] };
      const result = await api('/api/v1/inventory/receipts/', { method: 'POST', body: JSON.stringify(body) });
      const done = { ...result, item: `${item.product_name} ${item.variant_name}`.trim(), quantity: packs, unknownCost };
      // From a product page: back to the top of its category in the products list, saying what was received.
      if (prefilled?.root_category_id) {
        navigate(`/admin/products?category=${prefilled.root_category_id}`, { state: { received: done } });
        return;
      }
      setReceipt(done);
      setKey(crypto.randomUUID()); setQuantity('');
      // From a product page the same item stays ready for its next delivery; otherwise the form starts again.
      if (!prefilled || prefilled.picked) { startOver(); return; }
      else setPrefilled({ ...prefilled, supplier_name: details.supplier_name, unit_cost: packCost });
      setDetails({ ...(prefilled ? details : NEW_RECEIPT_COSTS), supplier_name: details.supplier_name, external_reference: "", payment_amount: "" });
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  const quick = Boolean(prefilled) && !editing && !opening;
  const money = (value) => Number(value || 0).toLocaleString();
  if (scanCode) return <>
    <h1>{opening ? "Add stock you already have" : "Receive stock"}</h1>
    <ScanReceiveForm key={scanCode} barcode={scanCode} opening={opening} onCancel={() => setScanCode("")}
      onDone={(done) => { setScanCode(""); setReceipt({ id: done.receipt_id, receipt_number: done.receipt_number, item: done.item, quantity: done.quantity, isNew: done.isNew }); }} />
  </>;
  return <>
    <h1>{opening ? "Add stock you already have" : "Receive stock"}</h1>
    {quick ? <div className="formCard receivePrefilled">
      <fieldset className="choiceGroup">
        <legend>What arrived?</legend>
        <div className="choiceGrid wideChoices">
          <button type="button" className="choiceCard selected" aria-pressed="true">
            <strong>This exact product</strong><span>{item.product_name} {item.variant_name} · {item.sku} · {already} in stock. Only the quantity is asked.</span>
          </button>
          <Link className="choiceCard" to={`/admin/products?similar=${item.product_id}`}>
            <strong>A similar product</strong><span>A different model, colour or price. Opens a new product filled in from this one; change what differs, then receive it.</span>
          </Link>
        </div>
      </fieldset>
      <p className="muted">{prefilled.unit_cost != null ? <>As last time: {prefilled.supplier_name ? <>from <b>{prefilled.supplier_name}</b> </> : ""}at <b>{money(cost)}</b> {size > 1 ? `a ${piece.replace(/s$/, "")}` : "each"},</>
        : <>No delivery of this product is recorded yet, so its buying price{prefilled.supplier_name ? "" : " and supplier"} {prefilled.supplier_name ? "is" : "are"} asked this once. Then:</>}
        {" "}{details.document_status === "NO_DOCUMENT" ? "no supplier document" : "with a supplier invoice"}, {PAID[details.payment_method] || "owed to the supplier"},
        {" "}{shelf ? <>placed in <b>{shelf.display_name || shelf.code}</b></> : "not on a shelf yet"}.</p>
      <button type="button" className="secondary" onClick={() => {
        setEditing(true);
        if (details.payment_method && !details.payment_amount) setDetails({ ...details, payment_amount: String(goodsTotal || "") });
      }}>Change</button>
      {prefilled.picked && <button type="button" className="secondary" onClick={startOver}>Choose another item</button>}
    </div> : <>
    <fieldset className="choiceGroup stockSource">
      <legend>Where is this stock from?</legend>
      <div className="choiceGrid wideChoices">
        {SOURCES.map((option) => <button type="button" key={option.id} className={`choiceCard${source === option.id ? " selected" : ""}`}
          aria-pressed={source === option.id} onClick={() => { setSource(option.id); setError(""); }}>
          <strong>{option.label}</strong><span>{option.hint}</span>
        </button>)}
      </div>
    </fieldset>
    <p>{opening ? "Find the item, then count how many you have now. Repeat for each item." : "Choose an item, enter how many arrived and the buying price for one. You can assign shelves later."}</p>
    <p><Link to="/admin/products">Item not listed? Add it first</Link>{!opening && <> · <Link to="/admin/receive">Receive several items or choose shelves</Link></>}</p>
    <ProductSearch value={query} onChange={setQuery} endpoint="/api/v1/inventory/variants/search/" minLength={1} limit={50} onSelect={pick} renderResult={row => <span>{row.product_name} — {row.variant_name} · {row.sku} · {Number(row.available)} in stock</span>} placeholder="Find item by name or barcode" />
    <div className="scanReceiveStart">
      <ScanItemButton onCode={scanned} />
      <form className="scanTyped" onSubmit={(event) => { event.preventDefault(); if (typedCode.trim()) { scanned(typedCode.trim()); setTypedCode(""); } }}>
        <label>Or type the barcode (a USB scanner types it here)
          <input value={typedCode} onChange={(e) => setTypedCode(e.target.value)} inputMode="numeric" autoComplete="off" /></label>
        <button className="secondary">Open it</button>
      </form>
      <small className="muted">Scanning opens the item's details, filled in, with anything missing listed. A new barcode starts a new product with its category and prices suggested.</small>
    </div>
    </>}
    {item && !quick && <p>Selected: {item.product_name} {item.variant_name} · {item.sku}{item.available != null && <> · <strong>{already} already in stock</strong></>}</p>}
    {item && opening && already > 0 && <p className="notice warning" role="note">
      The system already has <strong>{already}</strong> of this item. Whatever you enter below is <strong>added</strong> to it.
      To fix a wrong count instead, use <Link to={`/admin/adjust-stock?variant=${item.id}`}>Adjust stock</Link>.
    </p>}
    <form onSubmit={submit}>
      {size > 1 && <p className="muted" role="note">This item is sold in packs of {size} {piece}. Enter {piece} here; they are kept as packs.</p>}
      <label>{opening ? (already > 0 ? (piece.trim() ? `Add (${piece.trim()})` : "Add") : (piece.trim() ? `In stock (${piece.trim()})` : "In stock")) : size > 1 ? `Arrived (${piece})` : "Quantity received"}<input type="number" min="0.001" step="0.001" required ref={quantityBox} value={quantity} onChange={(e) => setQuantity(e.target.value)} /></label>
      {size > 1 && Number(quantity) > 0 && <small className="muted" role="status">= {packs} packs of {size}{cost !== "" && Number(cost) > 0 ? `, bought at ${packCost} a pack` : ""}.</small>}
      {!quick && <label>{size > 1 ? `Buying price (one ${piece.replace(/s$/, "")}${opening ? ", optional" : ""})` : opening ? "Buying price (optional)" : "Buying price"}
        <input type="number" min={opening ? "0" : "0.01"} step="0.01" required={!opening} value={cost} onChange={(e) => setCost(e.target.value)} placeholder={opening ? "Leave empty if unknown" : undefined} />
      </label>}
      {opening && <small className="muted">Unknown buying price? Leave it empty. The stock can still be sold; it is marked cost pending until you add the price, so profit is not guessed.</small>}
      {quick && prefilled.unit_cost == null && <label>{size > 1 ? `Buying price (one ${piece.replace(/s$/, "")})` : "Buying price"}
        <input type="number" min="0.01" step="0.01" required value={cost} onChange={(e) => setCost(e.target.value)} /></label>}
      {quick && !prefilled.supplier_name && <SupplierPicker value={details.supplier_name} onChange={(supplier_name) => setDetails({ ...details, supplier_name })} />}
      {quick && details.document_status !== "NO_DOCUMENT" && <ReceiptDocumentFields details={details} onChange={setDetails} />}
      {quick && Number(quantity) > 0 && <small className="muted" role="status">Total {money(goodsTotal)}{details.payment_method ? `, ${PAID[details.payment_method]}` : ", owed to the supplier"}.</small>}
      {!opening && !quick && <>
        <SupplierPicker value={details.supplier_name} onChange={(supplier_name) => setDetails({ ...details, supplier_name })} />
        <ReceiptDocumentFields details={details} onChange={setDetails} />
        <ReceiptCostFields details={details} onChange={setDetails} goodsTotal={goodsTotal} />
      </>}
      <button disabled={!item || busy}>{busy ? 'Recording…' : opening ? 'Add to my stock' : 'Receive stock'}</button>
      <FormError title="Could not record the stock." message={error} />
      {receipt && <FormSuccess>{receipt.isNew ? "New product saved and " : ""}{receipt.quantity} × {receipt.item} added{receipt.unknownCost ? " (cost pending)" : ""}. <Link to={`/admin/receipts/${receipt.id}`}>View record {receipt.receipt_number}</Link></FormSuccess>}
    </form>
  </>;
}
