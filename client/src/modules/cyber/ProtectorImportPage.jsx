import { useState } from "react";
import { Link } from "react-router-dom";
import { FormError } from "../../components/forms/FormNotice";
import { useAuth } from "../../core/auth/AuthContext";
import { confirmAction } from "../../core/ui/alerts";
import { checkProtectors, FITS, saveProtectors } from "./protectorsApi";
import { Fit } from "./ProtectorParts";
import "./protectors.css";

const EXAMPLE = `{
  "code": "SP-001",
  "name": "Example glass",
  "brand": "Example",
  "type": "11D",
  "notch_style": "waterdrop",
  "buying_price": 50,
  "selling_price": 150,
  "quantity": 10,
  "low_stock_level": 2,
  "storage_location": "Drawer 2, box 3",
  "notes": "",
  "compatibility": [
    {"brand": "Tecno", "models": ["Spark 8C", "Spark 9"], "status": "printed"},
    {"brand": "Samsung", "models": [{"name": "A03s", "aliases": ["A037"]}], "status": "unclear"}
  ]
}`;
const LABELS = { name: "Name", brand: "Brand", type: "Type", notch_style: "Notch style", storage_location: "Place", notes: "Notes", buying_price: "Buying price", selling_price: "Selling price",
  quantity: "Quantity", low_stock_level: "Low stock level", is_active: "Active" };
const ACTIONS = { new: "New", updated: "Updated", same: "No change", error: "Error" };
const NUMBERS = new Set(["buying_price", "selling_price", "quantity", "low_stock_level"]);
const shown = (field, value) => (value === null || value === undefined || value === "" ? "none" : typeof value === "boolean" ? (value ? "yes" : "no") : NUMBERS.has(field) ? Number(value).toLocaleString() : value);

function Row({ row }) {
  const { phones } = row;
  return (
    <li className={`importRow import-${row.action}`}>
      <h3><span className="fitBadge">{ACTIONS[row.action]}</span> {row.code || `Row ${row.number}`} {row.name}</h3>
      {row.errors.map((text) => <p key={text} className="importError">{text}</p>)}
      {row.warnings.map((text) => <p key={text} className="importWarning">{text}</p>)}
      {row.changes.length > 0 && <dl>{row.changes.map(({ field, old, new: value }) => (
        <div key={field}><dt>{LABELS[field]}</dt><dd>{row.action === "new" ? shown(field, value) : <><s>{shown(field, old)}</s> → <b>{shown(field, value)}</b>{field === "quantity" && row.added && ` (${Number(row.added).toLocaleString()} added)`}</>}</dd></div>))}</dl>}
      {phones.names.length > 0 && <details><summary>{phones.names.length} {phones.names.length === 1 ? "phone" : "phones"}{phones.new ? `, ${phones.new} added` : ""}{phones.changed ? `, ${phones.changed} changed` : ""}{phones.kept.length ? `, ${phones.kept.length} kept as tested` : ""}</summary>
        <ul>{phones.names.map((each) => <li key={each.phone}>{each.phone}{each.aliases.length > 0 && ` (also ${each.aliases.join(", ")})`} <Fit status={each.status} />{each.action === "kept" && <small className="muted"> not changed, it was tested</small>}</li>)}</ul></details>}
    </li>
  );
}

export function ProtectorImportPage() {
  const { user } = useAuth();
  const [text, setText] = useState("");
  const [checked, setChecked] = useState(null);
  const [done, setDone] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = async (action) => { setBusy(true); setError(""); try { await action(); } catch (err) { setError(err.message); } finally { setBusy(false); } };
  const check = () => run(async () => { setDone(null); setChecked(null); setChecked(await checkProtectors(text)); });
  const save = () => run(async () => {
    const warned = checked.rows.filter((row) => row.warnings.length);
    if (warned.length && !(await confirmAction({ title: "Save with these warnings?", text: warned.map((row) => `${row.code}: ${row.warnings.join(" ")}`).join("\n").slice(0, 900), confirmButtonText: "Save all" }))) return;
    try {
      setDone(await saveProtectors(text, checked.seen));
      setText("");
    } finally { setChecked(null); }
  });
  if (!["OWNER", "ADMIN"].includes(user?.roles?.[0])) return <p role="alert">Only the business owner or an admin can import protectors.</p>;
  const { summary } = checked || {};
  return (
    <section className="protectorsPage">
      <span className="eyebrow">Screen protectors</span>
      <h1>Import protectors</h1>
      <section className="formCard" aria-label="Paste">
        <label className="importBox">Paste the JSON: one protector, or a list of them
          <textarea rows={10} value={text} disabled={busy} spellCheck="false" autoCapitalize="none" placeholder='{"code": "SP-001", …}' onChange={(event) => { setText(event.target.value); setChecked(null); }} /></label>
        <div className="actionRow"><button type="button" disabled={busy || !text.trim()} onClick={() => void check()}>{busy ? "One moment…" : "Check it"}</button></div>
        <p className="muted">Nothing is saved until you have seen what will change.</p>
        <FormError message={error} />
      </section>
      {done && <section className="formCard" role="status"><h2>Saved</h2><p>{done.summary.new} new, {done.summary.updated} updated, {done.summary.same} without change.</p>
        <Link className="button" to="/admin/cyber/protectors">Go to the search</Link></section>}
      {checked && <section className="formCard" aria-label="What will change">
        <h2>What will change</h2>
        <p role="status">{summary.new} new, {summary.updated} updated, {summary.same} without change, <b>{summary.error} {summary.error === 1 ? "error" : "errors"}</b>. {checked.new_phones} new {checked.new_phones === 1 ? "phone name" : "phone names"}.</p>
        <ul className="importRows">{checked.rows.map((row) => <Row key={row.number} row={row} />)}</ul>
        {summary.error ? <p className="importError">Correct the errors above and check it again. Nothing is saved while there is one.</p>
          : <div className="actionRow"><button type="button" disabled={busy || !(summary.new + summary.updated)} onClick={() => void save()}>{summary.new + summary.updated ? `Save ${summary.new + summary.updated}` : "Nothing to save"}</button></div>}
      </section>}
      <details className="formCard"><summary>The format, with an example</summary>
        <pre className="importExample">{EXAMPLE}</pre>
        <ul>
          <li>A new code needs its name, quantity, buying price and selling price. For a code already here, what you leave out stays as it is.</li>
          <li><b>quantity</b> is how many there are in all. To add to what is there, such as while sorting a mixed-up pile, write <b>add_quantity</b> instead: &quot;add_quantity&quot;: 3 makes 5 into 8.</li>
          <li>Status: <b>printed</b> ({FITS.printed.toLowerCase()}), <b>unclear</b> (test first), <b>confirmed</b> or <b>does_not_fit</b> (tried on).</li>
          <li>Write each phone separately, with 4G and 5G apart when the packet does. &quot;aliases&quot; are other names of the same phone.</li>
          <li>What was tested in the shop is never changed, and no phone is removed.</li>
        </ul></details>
    </section>
  );
}
