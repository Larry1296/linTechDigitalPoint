import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { X } from "lucide-react";
import { useLiveRefresh } from "../../core/data/liveRefresh";
import { confirmAction } from "../../core/ui/alerts";
import { Empty, ErrorState, Loading } from "../../components/States";
import { FormField } from "../../components/forms/FormField";
import { FormError } from "../../components/forms/FormNotice";
import { checkProtectors, FITS, getFitChanges, getProtector, removePhone, saveProtectors } from "./protectorsApi";
import { askDamaged, Fit, FitButtons, money, Photo, Stock, useFitTaps, when } from "./ProtectorParts";
import { ProtectorForm } from "./ProtectorForm";
import "./protectors.css";

const KINDS = { test: "Tested", undo: "Undone", import: "Entered", removed: "Phone removed" };

function Changes({ changes, taps, named }) {
  return <ul className="fitChanges">{changes.map((change) => (
    <li key={change.id}><div><b>{change.phone}</b>{named && <> · <Link to={`/admin/cyber/protectors/${change.protector}`}>{change.code}</Link></>}
      <span>{KINDS[change.kind]}: {change.old_status ? FITS[change.old_status] : "not listed"} → {change.new_status ? FITS[change.new_status] : "not listed"}</span>
      <small className="muted">{change.by || "Someone no longer here"}, {when(change.at)}</small></div>
      {change.can_undo && <button type="button" className="secondary" disabled={taps.busy} aria-label={`Undo ${change.phone} ${change.code}`} onClick={() => void taps.undo(change.id)}>Undo</button>}</li>))}</ul>;
}

// Phones added by hand, through the same check as an import, so a phone written another way is not added twice.
function AddPhones({ item, onSaved }) {
  const [brand, setBrand] = useState("");
  const [models, setModels] = useState("");
  const [status, setStatus] = useState("printed");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const save = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const data = { code: item.code, compatibility: [{ brand, status, models: models.split(/[\n,]/).map((name) => name.trim()).filter(Boolean) }] };
      const checked = await checkProtectors(data);
      if (checked.rows[0].errors.length) throw new Error(checked.rows[0].errors.join(" "));
      await saveProtectors(data, checked.seen);
      setModels("");
      await onSaved();
    } catch (err) { setError(err.message); } finally { setBusy(false); }
  };
  return (
    <details className="formCard"><summary>Add phones it fits</summary>
      <form data-stay className="protectorForm" onSubmit={(event) => void save(event)}>
        <FormField label="Phone brand" type="text" value={brand} required maxLength={60} placeholder="Tecno" onChange={(event) => setBrand(event.target.value)} />
        <FormField label="Models, separated by commas" type="text" value={models} required placeholder="Spark 8C, Spark 9" onChange={(event) => setModels(event.target.value)} />
        <FormField label="How it is known"><select value={status} onChange={(event) => setStatus(event.target.value)}>
          <option value="printed">Printed on the packet</option><option value="unclear">Unclear, test first</option><option value="confirmed">Tried on and it fits</option></select></FormField>
        <div className="actionRow"><button type="submit" disabled={busy}>{busy ? "Adding…" : "Add"}</button></div>
        <FormError message={error} />
      </form>
    </details>
  );
}

export function ProtectorPage() {
  const { protectorId } = useParams();
  const [item, setItem] = useState(null);
  const [error, setError] = useState("");
  const [problem, setProblem] = useState("");
  const [editing, setEditing] = useState(false);
  const load = useCallback(() => getProtector(protectorId).then((found) => { setItem(found); setError(""); }, (err) => setError(err.message)), [protectorId]);
  useEffect(() => { void load(); }, [load]);
  useLiveRefresh(load);
  const taps = useFitTaps(load);
  const run = async (action) => { setProblem(""); try { if (await action() !== false) await load(); } catch (err) { setProblem(err.message); } };
  const activate = async () => {
    if (item.is_active && !(await confirmAction({ title: `Deactivate ${item.code}?`, text: "It leaves the search and the till. Its stock and history stay, and you can activate it again.", confirmButtonText: "Deactivate" }))) return false;
    const data = { code: item.code, is_active: !item.is_active };
    return saveProtectors(data, (await checkProtectors(data)).seen);
  };
  const takeOff = async (phone) => {
    if (!(await confirmAction({ title: `Remove ${phone.brand} ${phone.name}?`, text: `${item.code} will no longer be listed for this phone.`, confirmButtonText: "Remove" }))) return false;
    return removePhone(item.id, phone.id);
  };

  if (error && !item) return <ErrorState message={error} retry={() => void load()} />;
  if (!item) return <Loading />;
  const count = item.brands.reduce((sum, { phones }) => sum + phones.length, 0);
  return (
    <section className="protectorsPage">
      <span className="eyebrow">Screen protector</span>
      <h1>{item.code} {item.name}</h1>
      {editing ? <ProtectorForm item={item} onCancel={() => setEditing(false)} onSaved={async () => { setEditing(false); await load(); }} /> : <section className="formCard protectorHead" aria-label="Details">
        <Photo item={item} />
        <dl>
          <div><dt>Where</dt><dd>{item.place || "No place given"}</dd></div>
          <div><dt>Stock</dt><dd><Stock item={item} /></dd></div>
          <div><dt>Price with fitting</dt><dd><b>{money(item.selling_price)}</b></dd></div>
          {[["Brand", item.brand], ["Type", item.type], ["Notch", item.notch_style]].map(([name, value]) => value && <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}
          {item.manages && <><div><dt>Buying price</dt><dd>{item.buying_price == null ? "Not known" : money(item.buying_price)}</dd></div>
            <div><dt>Profit on each</dt><dd>{item.profit == null ? "Not known" : money(item.profit)}</dd></div></>}
          {!item.is_active && <div><dt>Status</dt><dd>Deactivated</dd></div>}
        </dl>
        {item.notes && <p>{item.notes}</p>}
        <div className="actionRow">
          {item.can_damage && item.is_active && Number(item.quantity) > 0 && <button type="button" className="secondary" onClick={() => void run(() => askDamaged(item))}>Broken during fitting</button>}
          {item.manages && <><button type="button" onClick={() => setEditing(true)}>Edit</button>
            <button type="button" className="secondary" onClick={() => void run(activate)}>{item.is_active ? "Deactivate" : "Activate"}</button></>}
        </div>
      </section>}
      {problem && <p className="formNotice formNoticeError" role="alert">{problem}</p>}
      {taps.notice}
      <h2>Phones ({count})</h2>
      {item.brands.map(({ brand, phones }) => (
        <section key={brand} className="formCard" aria-label={brand}><h3>{brand}</h3>
          <ul className="phoneRows">{phones.map((phone) => (
            <li key={phone.id}><div className="phoneName"><b>{phone.name}</b>{phone.aliases.length > 0 && <small className="muted">also {phone.aliases.join(", ")}</small>} <Fit status={phone.fit} />{phone.note && <small className="muted">{phone.note}</small>}</div>
              <FitButtons status={phone.fit} phone={`${brand} ${phone.name}`} busy={taps.busy} onTap={(fits) => void taps.tap(item.id, phone.id, fits)} />
              {item.manages && <button type="button" className="secondary phoneRemove" aria-label={`Remove ${brand} ${phone.name}`} onClick={() => void run(() => takeOff(phone))}><X size={16} /></button>}</li>))}</ul>
        </section>))}
      {!count && <Empty>No phones listed yet.</Empty>}
      {item.manages && <AddPhones item={item} onSaved={load} />}
      {item.history.length > 0 && <details className="formCard"><summary>{item.manages ? "History" : "What you changed"}</summary><Changes changes={item.history} taps={taps} /></details>}
    </section>
  );
}

export function NewProtectorPage() {
  const navigate = useNavigate();
  return <section className="protectorsPage"><span className="eyebrow">Screen protectors</span><h1>Add a protector</h1>
    <ProtectorForm onCancel={() => navigate("/admin/cyber/protectors")} onSaved={(id) => navigate(`/admin/cyber/protectors/${id}`)} /></section>;
}

export function FitChangesPage() {
  const [changes, setChanges] = useState(null);
  const [error, setError] = useState("");
  const load = useCallback(() => getFitChanges().then((data) => { setChanges(data.changes); setError(""); }, (err) => setError(err.message)), []);
  useEffect(() => { void load(); }, [load]);
  useLiveRefresh(load);
  const taps = useFitTaps(load);
  if (error && !changes) return <ErrorState message={error} retry={() => void load()} />;
  if (!changes) return <Loading />;
  return <section className="protectorsPage"><span className="eyebrow">Screen protectors</span><h1>Fit changes</h1>
    <p className="muted">Every &quot;Fits&quot; and &quot;Doesn&apos;t fit&quot; tapped, by whom and when, newest first.</p>
    {taps.notice}
    {changes.length ? <section className="formCard" aria-label="Changes"><Changes changes={changes} taps={taps} named /></section> : <Empty>Nothing changed yet.</Empty>}</section>;
}
