import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../core/api/client";
import { useAuth } from "../../core/auth/AuthContext";
import { BarcodeInput } from "../../core/scanner/BarcodeInput";
import { FormError } from "../../components/forms/FormNotice";
import { PhysicalLocationPicker } from "../../components/PhysicalLocationPicker";
import { loadZonesIfUsed } from "../digital-shop/api";
import { CategoryOptions, rackHolds } from "../products/categories";
import { DisplayImageInput } from "../products/components/DisplayImageInput";
import { SupplierPicker } from "./SupplierPicker";
import { NEW_RECEIPT_COSTS, ReceiptCostFields, ReceiptDocumentFields, receiptCostsPayload, receiptCostsProblem } from "./ReceiptCosts";

// What a product needs for its full details, in the words shown when one is still missing.
const DETAIL_WORDS = { brand: "Brand", selling_price: "Selling price", minimum_price: "Lowest price", minimum_stock: "Minimum stock",
  target_stock: "Target stock", shelf: "Shelf", image: "Photo" };
const NEW_BRAND = "__new__";
const text = (value) => (value == null ? "" : String(Number.isFinite(Number(value)) && value !== "" ? Number(value) : value));

// The product's fields as the form holds them, from an item found or a suggestion for a new one.
const fromFound = (found) => ({ name: found.name, variant_name: found.variant_name || "Standard", category_id: String(found.category_id || ""),
  brand_id: found.brand_id ? String(found.brand_id) : "", brand_name: "", selling_price: text(found.selling_price), minimum_price: text(found.minimum_price),
  minimum_stock: text(found.minimum_stock), target_stock: text(found.target_stock), shelf_id: found.shelf?.id || "" });

// Receiving by scanning the barcode (2026-12-11, owner): the item's details open in one form. An item the shop has is
// filled in with everything recorded, each field still editable, and what its full details lack is listed. A barcode
// no item has starts a new product: as its name is typed the category, brand, shelf, price and stock levels are
// suggested from the shop's closest products, and it may turn out to be one of them (recorded without a barcode).
// Saving records the details, the barcode, the shelf and the delivery together.
export function ScanReceiveForm({ barcode, opening = false, lockBarcode = false, detailsOnly = false, onDone, onCancel }) {
  const { user } = useAuth();
  const [code, setCode] = useState(barcode);
  const [found, setFound] = useState(undefined);  // undefined while looking, null for a new item
  const [fields, setFields] = useState({ name: "", variant_name: "Standard", category_id: "", brand_id: "", brand_name: "", selling_price: "",
    minimum_price: "", minimum_stock: "", target_stock: "", shelf_id: "" });
  const [touched, setTouched] = useState(() => new Set());
  const [suggested, setSuggested] = useState(null);
  const [similar, setSimilar] = useState([]);
  const [categories, setCategories] = useState([]);
  const [brands, setBrands] = useState([]);
  const [zones, setZones] = useState([]);
  const [photo, setPhoto] = useState(null);
  const [quantity, setQuantity] = useState("");
  const [cost, setCost] = useState("");
  const [details, setDetails] = useState({ ...NEW_RECEIPT_COSTS, supplier_name: "", external_reference: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [key] = useState(() => crypto.randomUUID());
  const quantityBox = useRef(null);
  const nameBox = useRef(null);
  const set = (name, value) => { setTouched((old) => new Set(old).add(name)); setFields((old) => ({ ...old, [name]: value })); };
  const applyItem = (item) => {
    setFound(item);
    setFields(fromFound(item));
    setTouched(new Set());
    if (item.unit_cost != null) setCost(String(Math.round(Number(item.unit_cost) * 100) / 100));
    if (item.supplier_name) setDetails((old) => ({ ...old, supplier_name: old.supplier_name || item.supplier_name }));
    setTimeout(() => quantityBox.current?.focus(), 0);
  };
  useEffect(() => {
    Promise.all([api("/api/v1/inventory/categories/available/"), api("/api/v1/catalog/brands/"), loadZonesIfUsed(user)])
      .then(([c, b, z]) => { setCategories(c || []); setBrands((b || []).filter((x) => x.active !== false)); setZones(z || []); })
      .catch(() => {});
    api(`/api/v1/inventory/scan/?barcode=${encodeURIComponent(barcode)}`)
      .then((data) => {
        // How the shop usually receives: with a supplier document or not, and how the supplier is paid.
        if (data.habit) setDetails((old) => ({ ...old, document_status: data.habit.document_status || old.document_status, payment_method: data.habit.payment_method || "" }));
        if (data.found) applyItem(data.found); else { setFound(null); setTimeout(() => nameBox.current?.focus(), 0); } })
      .catch((err) => { setFound(null); setError(err.message); });
  }, [barcode]);
  // A new item: suggestions follow the name as it is typed, filling only what was not typed by hand.
  useEffect(() => {
    if (found !== null || fields.name.trim().length < 2) return undefined;
    const timer = setTimeout(() => {
      api(`/api/v1/inventory/scan/?barcode=${encodeURIComponent(code)}&name=${encodeURIComponent(fields.name.trim())}`).then((data) => {
        const s = data.suggestion;
        setSimilar(data.similar || []);
        setSuggested(s);
        if (!s) return;
        const fill = { category_id: s.category_id ? String(s.category_id) : "", brand_id: s.brand_id ? String(s.brand_id) : "",
          selling_price: text(s.selling_price), minimum_price: text(s.minimum_price), minimum_stock: text(s.minimum_stock),
          target_stock: text(s.target_stock), shelf_id: s.shelf?.id || "" };
        setFields((old) => ({ ...old, ...Object.fromEntries(Object.entries(fill).filter(([name, value]) => !touched.has(name) && value !== "")) }));
      }).catch(() => {});
    }, 400);
    return () => clearTimeout(timer);
  }, [fields.name, found, code, touched]);
  const chooseSimilar = async (row) => {
    setError("");
    try {
      const data = await api(`/api/v1/inventory/scan/?barcode=${encodeURIComponent(code)}&variant=${row.variant_id}`);
      if (data.found) applyItem(data.found);
    } catch (err) { setError(err.message); }
  };
  const shelfZones = useMemo(() => zones.map((zone) => ({ ...zone,
    stacks: (zone.stacks || []).filter((stack) => !fields.category_id || rackHolds(stack, categories, fields.category_id)) }))
    .filter((zone) => zone.stacks.length), [zones, categories, fields.category_id]);
  // What the full details still lack, worked out from what the form holds now.
  const missing = Object.keys(DETAIL_WORDS).filter((name) => {
    if (name === "brand") return !fields.brand_id || (fields.brand_id === NEW_BRAND && !fields.brand_name.trim());
    if (name === "shelf") return zones.length > 0 && !fields.shelf_id;
    if (name === "image") return !photo && !found?.has_image;
    return !(Number(fields[name]) > 0);
  });
  const isSuggested = (name) => found === null && suggested && !touched.has(name) && fields[name] !== "" && fields[name] != null;
  const hint = (name) => (isSuggested(name) ? <small className="scanSuggested">suggested{suggested.like ? ` from ${suggested.like}` : ""}</small> : null);
  const submit = async (event) => {
    event.preventDefault();
    if (busy) return;
    // A payment made as usual pays this delivery in full unless an amount is typed.
    const total = Number(quantity || 0) * Number(cost || 0);
    const sendDetails = details.payment_method && !details.payment_amount ? { ...details, payment_amount: String(total) } : details;
    const problem = !fields.name.trim() ? "Enter the product's name." : !fields.category_id ? "Choose the category."
      : !(Number(fields.selling_price) > 0) ? "Enter the selling price." : detailsOnly ? "" : !(Number(quantity) > 0) ? "Enter how many arrived."
      : opening ? "" : receiptCostsProblem(sendDetails) || (!(Number(cost) > 0) ? "Enter the buying price for one." : "");
    if (problem) { setError(problem); return; }
    setBusy(true); setError("");
    const newBrand = fields.brand_id === NEW_BRAND;
    try {
      const result = await api("/api/v1/inventory/scan/receive/", { method: "POST", body: JSON.stringify({
        barcode: code, variant_id: found?.variant_id || null, name: fields.name.trim(), variant_name: fields.variant_name.trim() || "Standard",
        category_id: Number(fields.category_id), ...(newBrand ? { brand_name: fields.brand_name.trim() } : { brand_id: fields.brand_id ? Number(fields.brand_id) : null }),
        selling_price: fields.selling_price, minimum_price: fields.minimum_price || "0", minimum_stock: fields.minimum_stock || "0",
        target_stock: fields.target_stock || "0", shelf_id: fields.shelf_id || null, quantity, unit_cost: cost, opening, details_only: detailsOnly,
        receipt: opening ? {} : receiptCostsPayload(sendDetails), idempotency_key: key }) });
      if (photo && result.product_id) {
        const form = new FormData();
        form.append("display_image", photo);
        await api(`/api/v1/catalog/products/${result.product_id}/display-image/`, { method: "POST", body: form }).catch(() => {});
      }
      onDone({ ...result, barcode: code, item: `${fields.name.trim()} ${fields.variant_name === "Standard" ? "" : fields.variant_name}`.trim(), quantity: Number(quantity),
        isNew: !found });
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };
  if (found === undefined) return <p className="muted" role="status">Looking up {barcode}…</p>;
  const goods = Number(quantity || 0) * Number(cost || 0);
  return (
    <form className="formCard scanReceive" onSubmit={(event) => void submit(event)} aria-label="Scanned item">
      <h2>{found ? `${found.name}${found.variant_name && found.variant_name !== "Standard" ? ` · ${found.variant_name}` : ""}` : "New item"}</h2>
      <p className="muted">{found ? <>Already in the shop: {Number(found.available).toLocaleString()} in stock. Everything recorded is filled in; change anything that is wrong.</>
        : <>No item has the barcode {code} yet. Type its name: the category, brand, shelf and prices are suggested from your similar items.</>}</p>
      {missing.length > 0 ? <p className="scanMissing" role="note"><b>Missing for full details:</b> {missing.map((name) => DETAIL_WORDS[name]).join(" · ")}</p>
        : <p className="scanComplete" role="note">All the details are filled in.</p>}
      <fieldset className="loanFields">
        <legend>Product</legend>
        {lockBarcode ? <label>Barcode<input value={code} readOnly aria-readonly="true" /></label>
          : <label>Barcode<BarcodeInput value={code} onChange={setCode} /></label>}
        <label>Product name<input ref={nameBox} value={fields.name} onChange={(e) => set("name", e.target.value)} required autoComplete="off" /></label>
        {found === null && similar.length > 0 && <div className="scanSimilar">
          <small>Is it one of these? It may be recorded without its barcode.</small>
          <ul>{similar.slice(0, 3).map((row) => <li key={row.variant_id}>
            <span>{row.name}{row.variant_name !== "Standard" ? ` · ${row.variant_name}` : ""} · {row.category}{row.barcode ? ` · barcode ${row.barcode}` : ""}</span>
            {!row.barcode && <button type="button" className="secondary" onClick={() => void chooseSimilar(row)}>It's this one</button>}
          </li>)}</ul>
        </div>}
        <label>Type (size, colour)<input value={fields.variant_name} onChange={(e) => set("variant_name", e.target.value)} autoComplete="off" /></label>
        <label>Category {hint("category_id")}<select value={fields.category_id} onChange={(e) => set("category_id", e.target.value)} required>
          <option value="">Choose category</option><CategoryOptions categories={categories} /></select></label>
        <label>Brand {hint("brand_id")}<select value={fields.brand_id} onChange={(e) => set("brand_id", e.target.value)}>
          <option value="">No brand</option>{brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
          <option value={NEW_BRAND}>A new brand…</option></select></label>
        {fields.brand_id === NEW_BRAND && <label>New brand name<input value={fields.brand_name} onChange={(e) => set("brand_name", e.target.value)} autoComplete="off" /></label>}
        {zones.length > 0 && <div>{hint("shelf_id")}<PhysicalLocationPicker key={fields.category_id} zones={shelfZones} value={fields.shelf_id}
          onChange={(value) => { if (value !== "" || touched.has("shelf_id")) set("shelf_id", value); }} /></div>}
        <label>Selling price {hint("selling_price")}<input type="number" min="0.01" step="0.01" value={fields.selling_price} onChange={(e) => set("selling_price", e.target.value)} required /></label>
        <label>Lowest price {hint("minimum_price")}<input type="number" min="0" step="0.01" value={fields.minimum_price} onChange={(e) => set("minimum_price", e.target.value)}
          placeholder="Leave empty for no bargaining" /></label>
        <label>Minimum stock {hint("minimum_stock")}<input type="number" min="0" step="0.001" value={fields.minimum_stock} onChange={(e) => set("minimum_stock", e.target.value)} /></label>
        <label>Target stock {hint("target_stock")}<input type="number" min="0" step="0.001" value={fields.target_stock} onChange={(e) => set("target_stock", e.target.value)} /></label>
        {!found?.has_image && <DisplayImageInput file={photo} onChange={setPhoto} />}
      </fieldset>
      {!detailsOnly && <fieldset className="loanFields">
        <legend>{opening ? "Stock you have" : "This delivery"}</legend>
        <label>{opening ? "How many you have" : "Quantity received"}<input ref={quantityBox} type="number" min="0.001" step="0.001" value={quantity}
          onChange={(e) => setQuantity(e.target.value)} required /></label>
        <label>{opening ? "Buying price for one (optional)" : "Buying price for one"}<input type="number" min={opening ? "0" : "0.01"} step="0.01" value={cost}
          onChange={(e) => setCost(e.target.value)} required={!opening} /></label>
        {!opening && <>
          <SupplierPicker value={details.supplier_name} onChange={(supplier_name) => setDetails({ ...details, supplier_name })} />
          <ReceiptDocumentFields details={details} onChange={setDetails} />
          <ReceiptCostFields details={details} onChange={setDetails} goodsTotal={goods} />
        </>}
      </fieldset>}
      <div className="actionRow">
        <button disabled={busy}>{busy ? "Saving…" : detailsOnly ? (found ? "Confirm details" : "Add product") : found ? "Save and receive" : "Add product and receive"}</button>
        <button type="button" className="secondary" onClick={onCancel}>Cancel</button>
      </div>
      <FormError title="Could not save it." message={error} />
      {found === null && <small className="muted">The item is saved with this barcode, so the next scan at the till or here finds it. <Link to="/admin/products">All products</Link></small>}
    </form>
  );
}
