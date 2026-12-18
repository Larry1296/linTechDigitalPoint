import { useState } from "react";
import { FormField } from "../../components/forms/FormField";
import { FormError } from "../../components/forms/FormNotice";
import { confirmAction } from "../../core/ui/alerts";
import { checkProtectors, getProtector, savePhoto, saveProtectors } from "./protectorsApi";

const FIELDS = ["name", "brand", "type", "notch_style", "storage_location", "notes", "buying_price", "selling_price", "quantity", "low_stock_level"];
const NUMBERS = new Set(["buying_price", "selling_price", "quantity", "low_stock_level"]);
const NEEDED = { quantity: "quantity", buying_price: "buying price", selling_price: "selling price" };
const plain = (value) => (value === null || value === undefined ? "" : String(value));
const start = (item, key) => {
  const value = plain(item?.[key === "quantity" ? "on_hand" : key]); // counted with those set aside for customers
  return NUMBERS.has(key) && value !== "" ? String(Number(value)) : value;
};

// One protector, new or being changed. Only what was changed is sent, and what it would do is checked before saving,
// the same way as an import.
export function ProtectorForm({ item, onSaved, onCancel }) {
  const [code, setCode] = useState("");
  const [values, setValues] = useState(() => Object.fromEntries(FIELDS.map((key) => [key, start(item, key)])));
  const [photo, setPhoto] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const field = (key, label, props = {}) => (
    <FormField label={label} name={key} value={values[key]} onChange={(event) => setValues((now) => ({ ...now, [key]: event.target.value }))}
      {...(NUMBERS.has(key) ? { type: "number", min: "0", step: key.endsWith("price") ? "0.01" : "1", inputMode: "decimal" } : { type: "text" })} {...props} />);

  const save = async (event) => {
    event.preventDefault();
    const changed = Object.fromEntries(FIELDS.filter((key) => values[key] !== start(item, key)).map((key) => [key, values[key]]));
    const emptied = Object.keys(NEEDED).find((key) => changed[key] === "");
    if (emptied) return setError(`Enter the ${NEEDED[emptied]}. It cannot be left empty; type 0 if you mean zero.`); // never saved as 0
    const data = { code: item ? item.code : code, ...changed };
    setBusy(true);
    setError("");
    try {
      const checked = await checkProtectors(data, true);
      const [row] = checked.rows;
      if (!item && row.action !== "new" && !row.errors.length) throw new Error(`${row.code} is already there: ${row.name}. Open it to change it, or use another code.`);
      if (row.errors.length) throw new Error(row.errors.join(" "));
      if (row.warnings.length && !(await confirmAction({ title: "Save this?", text: row.warnings.join(" "), confirmButtonText: "Save" }))) return;
      const saved = await saveProtectors(data, checked.seen, true);
      if (photo) {
        const product = item?.product ?? (await getProtector(saved.rows[0].id)).product;
        await savePhoto(product, photo);
      }
      await onSaved(saved.rows[0].id);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="formCard protectorForm" data-stay onSubmit={(event) => void save(event)}>
      <h2>{item ? `Edit ${item.code}` : "Add a protector"}</h2>
      {!item && <FormField label="Code on the packet" type="text" value={code} required maxLength={64} placeholder="SP-001" autoCapitalize="characters" onChange={(event) => setCode(event.target.value)} />}
      {field("name", "Name", { required: true, maxLength: 180 })}
      {field("brand", "Brand", { maxLength: 120 })}
      {field("type", "Type", { maxLength: 80, placeholder: "11D full glue" })}
      {field("notch_style", "Notch style", { maxLength: 80, placeholder: "Waterdrop" })}
      {field("selling_price", "Selling price, with fitting", { required: true })}
      {field("buying_price", item ? "Buying price of the next ones" : "Buying price", { required: !item || start(item, "buying_price") !== "" })}
      {field("quantity", "How many in stock", { required: true })}
      {field("low_stock_level", "Warn when this many are left")}
      {field("storage_location", "Where it is kept", { maxLength: 120, placeholder: "Drawer 2, box 3" })}
      {field("notes", "Notes", { maxLength: 2000 })}
      <FormField label="Photo (JPEG, PNG or WebP)"><input type="file" accept="image/jpeg,image/png,image/webp" onChange={(event) => setPhoto(event.target.files?.[0] || null)} /></FormField>
      <div className="actionRow"><button type="submit" disabled={busy}>{busy ? "Saving…" : "Save"}</button>
        <button type="button" className="secondary" disabled={busy} onClick={onCancel}>Cancel</button></div>
      <FormError message={error} />
    </form>
  );
}
