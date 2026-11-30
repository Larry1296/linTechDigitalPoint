import { useEffect, useState } from "react";
import { api } from "../../core/api/client";
import { useAuth } from "../../core/auth/AuthContext";
import { businessCurrency, businessToday } from "../../core/organization/presentation";
import { askForm } from "../../core/ui/alerts";
import { useLiveRefresh } from "../../core/data/liveRefresh";
import { Empty, ErrorState, Loading } from "../../components/States";
import { FormField } from "../../components/forms/FormField";
import { FormError, FormSuccess } from "../../components/forms/FormNotice";

const money = (value) => `${businessCurrency()} ${Number(value || 0).toLocaleString(undefined, { maximumFractionDigits: 2 })}`;
const PERIODS = [["all", "Since the start"], ["month", "This month"], ["week", "This week"]];
const day = (value) => new Date(value).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
const when = (value) => new Date(value).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const services = (count) => `${count} ${count === 1 ? "service" : "services"}`;
const LAST = "dukaflow.doneBy";

function remembered() {
  try { return localStorage.getItem(LAST) || ""; } catch { return ""; }
}

function remember(id) {
  try { localStorage.setItem(LAST, String(id)); } catch { /* the choice is only a convenience */ }
}

// The business's workers still at work, for choosing who did a service. Empty when it lists none.
export function useWorkers() {
  const [workers, setWorkers] = useState([]);
  useEffect(() => {
    let live = true;
    Promise.resolve(api("/api/v1/cyber/workers/")).then((data) => { if (live) setWorkers((data?.workers || []).filter((w) => w.active)); }).catch(() => {});
    return () => { live = false; };
  }, []);
  return workers;
}

// Who did it: asked on every service recorded once the business lists its workers. This device remembers the last
// choice, so a barber recording on their own phone has themselves ready.
export function DoneBy({ workers, value, onChange, disabled }) {
  useEffect(() => {
    if (!workers.length || value) return;
    const last = remembered();
    if (workers.some((w) => String(w.id) === last)) onChange(last);
    else if (workers.length === 1) onChange(String(workers[0].id));
  }, [workers]);
  if (!workers.length) return null;
  return (
    <FormField label="Done by">
      <select value={value} required disabled={disabled} onChange={(event) => { onChange(event.target.value); remember(event.target.value); }}>
        <option value="">Choose who did it</option>
        {workers.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
      </select>
    </FormField>
  );
}

function WorkerForm({ worker, onSaved, onCancel }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submit = async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    setBusy(true);
    setError("");
    try {
      const body = { name: values.name, phone: values.phone || "", pay_share: values.pay_share || "0" };
      const saved = worker
        ? await api(`/api/v1/cyber/workers/${worker.id}/`, { method: "PATCH", body: JSON.stringify(body) })
        : await api("/api/v1/cyber/workers/", { method: "POST", body: JSON.stringify(body) });
      if (!worker) event.currentTarget?.reset?.();
      await onSaved(saved);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <form className="formCard" onSubmit={(event) => void submit(event)} aria-label={worker ? `Edit ${worker.name}` : "Add a worker"}>
      <h2>{worker ? `Edit ${worker.name}` : "Add a worker"}</h2>
      <fieldset disabled={busy} className="loanFields">
        <FormField label="Name" name="name" required maxLength={120} defaultValue={worker?.name || ""} placeholder="e.g. Juma" autoComplete="off" />
        <FormField label="Phone (optional)" name="phone" maxLength={30} defaultValue={worker?.phone || ""} inputMode="tel" autoComplete="off" />
        <FormField label="Their share (%)" name="pay_share" type="number" min="0" max="100" step="0.01" required
          defaultValue={worker ? Number(worker.pay_share) : ""} placeholder="e.g. 40, or 0 on a salary" />
      </fieldset>
      <p className="muted">Their share is the part of what their services bring in that is theirs. Put 0 for someone on a salary; record a
        salary when you pay it, with Pay.{worker && " A new share counts for services from now on; what was already earned stays."}</p>
      <div className="actionRow">
        <button disabled={busy}>{busy ? "Saving…" : worker ? "Save" : "Add worker"}</button>
        {onCancel && <button type="button" className="secondary" onClick={onCancel}>Cancel</button>}
      </div>
      <FormError title="Could not save the worker." message={error} />
    </form>
  );
}

async function askPay(worker) {
  const owed = Number(worker.to_pay || 0);
  return askForm({
    title: `Pay ${worker.name}`,
    text: owed > 0 ? `Still to pay: ${money(owed)}.` : "Nothing is owed from their share. Pay a salary or an advance here.",
    confirmButtonText: "Pay",
    fields: [
      { name: "amount", label: "Amount", type: "number", required: true, min: "0.01", step: "0.01", value: owed > 0 ? String(owed) : "" },
      { name: "payment_method", label: "Paid by", type: "select", value: "CASH", required: true,
        options: [["CASH", "Cash"], ["MPESA", "M-Pesa"], ["BANK", "Bank"], ["OTHER", "Other"]] },
      { name: "paid_on", label: "Day paid", type: "date", value: businessToday(), required: true },
      { name: "note", label: "Note", placeholder: "e.g. week of 24 Nov, advance" },
    ],
  });
}

function WorkerDetail({ id, onChanged, onClose }) {
  const { user } = useAuth();
  const canPay = Boolean(user?.permissions?.includes("accounting.add_expense"));
  const [worker, setWorker] = useState(null);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const [editing, setEditing] = useState(false);
  const load = async () => {
    try { setWorker(await api(`/api/v1/cyber/workers/${id}/`)); setError(""); } catch (err) { setError(err.message); }
  };
  useEffect(() => { void load(); }, [id]);
  if (error && !worker) return <ErrorState message={error} retry={load} />;
  if (!worker) return <Loading />;
  const changed = async (saved) => { setWorker(saved); setEditing(false); await onChanged(); };
  const pay = async () => {
    const values = await askPay(worker);
    if (!values) return;
    setDone("");
    try {
      const saved = await api(`/api/v1/cyber/workers/${worker.id}/pay/`, { method: "POST",
        body: JSON.stringify({ ...values, idempotency_key: crypto.randomUUID() }) });
      setDone(`${money(values.amount)} paid to ${worker.name}, recorded under Money spent as Staff pay.`);
      await changed(saved);
    } catch (err) {
      setError(err.message);
    }
  };
  const setActive = async (active) => {
    try {
      await changed(await api(`/api/v1/cyber/workers/${worker.id}/`, { method: "PATCH", body: JSON.stringify({ active }) }));
    } catch (err) {
      setError(err.message);
    }
  };
  return (
    <section className="formCard" aria-label={worker.name}>
      <div className="saleHeading">
        <h2>{worker.name}{!worker.active && <small className="muted"> · no longer works here</small>}</h2>
        <div className="actionRow">
          {canPay && <button type="button" onClick={() => void pay()}>Pay</button>}
          <button type="button" className="secondary" onClick={() => setEditing((on) => !on)}>Edit</button>
          <button type="button" className="secondary" onClick={onClose}>Close</button>
        </div>
      </div>
      <p className="muted">Share {Number(worker.pay_share)}%{worker.phone && ` · ${worker.phone}`}</p>
      <dl className="loanFigures">
        <div><dt>Brought in since the start</dt><dd><strong>{money(worker.all.brought_in)}</strong><small> · {services(worker.all.services)}</small></dd></div>
        <div><dt>Their share earned</dt><dd><strong>{money(worker.all.earned)}</strong></dd></div>
        <div><dt>Paid</dt><dd><strong>{money(worker.paid)}</strong></dd></div>
        <div><dt>Still to pay</dt><dd><strong>{money(worker.to_pay)}</strong></dd></div>
      </dl>
      {done && <FormSuccess message={done} />}
      <FormError title="Could not do that." message={error} />
      {editing && <WorkerForm worker={worker} onSaved={changed} onCancel={() => setEditing(false)} />}
      <h3>Last services done</h3>
      {!worker.recent.length ? <Empty>No services recorded for {worker.name} yet.</Empty> : (
        <table className="incomeTable">
          <thead><tr><th>When</th><th>Services</th><th>Brought in</th><th>Their share</th></tr></thead>
          <tbody>{worker.recent.map((job) => (
            <tr key={job.id}><td>{when(job.when)}</td><td>{job.services}{job.customer && <small className="muted"> · {job.customer}</small>}</td>
              <td>{money(job.total)}</td><td>{money(job.earned)}</td></tr>
          ))}</tbody>
        </table>
      )}
      <h3>Pay given</h3>
      {!worker.payments.length ? <Empty>Nothing paid yet.</Empty> : (
        <table className="incomeTable">
          <thead><tr><th>Day</th><th>Amount</th><th>Note</th></tr></thead>
          <tbody>{worker.payments.map((p) => <tr key={p.id}><td>{day(p.paid_on)}</td><td>{money(p.amount)}</td><td>{p.note}</td></tr>)}</tbody>
        </table>
      )}
      <div className="actionRow">
        {worker.active
          ? <button type="button" className="secondary" onClick={() => void setActive(false)}>No longer works here</button>
          : <button type="button" className="secondary" onClick={() => void setActive(true)}>Back at work</button>}
      </div>
    </section>
  );
}

/* The people who do the services: what each one has brought in (this week, this month, since the start), what their
 * share earned, what they were paid and what is still to pay. Paying one is a Staff pay expense, so profit counts it. */
export function WorkersPage() {
  const [data, setData] = useState(undefined);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(null);
  const [adding, setAdding] = useState(false);
  const load = async () => {
    try { setData(await api("/api/v1/cyber/workers/")); setError(""); } catch (err) { setError(err.message); }
  };
  useEffect(() => { void load(); }, []);
  useLiveRefresh(load);
  if (error && !data) return <ErrorState message={error} retry={load} />;
  if (!data) return <Loading />;
  const rows = data.workers || [];
  const atWork = rows.filter((w) => w.active);
  const left = rows.filter((w) => !w.active);
  const table = (list) => (
    <table className="incomeTable">
      <thead><tr><th>Worker</th>{PERIODS.map(([key, name]) => <th key={key}>{name}</th>)}<th>Still to pay</th></tr></thead>
      <tbody>{list.map((w) => (
        <tr key={w.id} className={w.active ? undefined : "muted"}>
          <td><button type="button" className="linkButton" onClick={() => setOpen(w.id)}>{w.name}</button>
            <small className="muted">{Number(w.pay_share) > 0 ? `${Number(w.pay_share)}% share` : "On a salary"}</small></td>
          {PERIODS.map(([key]) => <td key={key}>{money(w[key].brought_in)}<small className="muted"> · {services(w[key].services)}</small></td>)}
          <td><strong>{money(w.to_pay)}</strong></td>
        </tr>
      ))}</tbody>
    </table>
  );
  return (
    <>
      <span className="eyebrow">Services</span>
      <h1>Workers</h1>
      <p className="muted">Who does the services, what each one brings in, and their pay. Every service recorded names who did it.</p>
      {rows.length > 0 && (
        <dl className="loanFigures">
          {PERIODS.map(([key, name]) => <div key={key}><dt>Brought in {name.toLowerCase()}</dt><dd><strong>{money(data.totals[key].brought_in)}</strong>
            <small> · {services(data.totals[key].services)}</small></dd></div>)}
          <div><dt>Still to pay</dt><dd><strong>{money(data.totals.to_pay)}</strong></dd></div>
        </dl>
      )}
      {open && <WorkerDetail key={open} id={open} onChanged={load} onClose={() => setOpen(null)} />}
      <section aria-labelledby="workers-heading">
        <div className="saleHeading">
          <h2 id="workers-heading">At work</h2>
          {!adding && <div className="actionRow"><button type="button" onClick={() => setAdding(true)}>+ Add a worker</button></div>}
        </div>
        {adding && <WorkerForm onSaved={async () => { setAdding(false); await load(); }} onCancel={() => setAdding(false)} />}
        {atWork.length ? table(atWork) : <Empty>No workers yet. Add each barber or stylist with their share, then choose who did each service when you record it.</Empty>}
      </section>
      {left.length > 0 && (
        <section aria-labelledby="left-heading">
          <h2 id="left-heading">No longer work here</h2>
          {table(left)}
        </section>
      )}
    </>
  );
}
