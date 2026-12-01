import { Pager, usePages } from "../../components/Pager";
import { businessCurrency, businessNow, businessToday } from "../../core/organization/presentation";
import { useTranslation } from "../../core/i18n";
import { useEffect, useState } from "react";
import { api } from "../../core/api/client";
import { useAuth } from "../../core/auth/AuthContext";
import { businessParts, hasParts } from "../../core/organization/MoneyModeChoice";
import { ErrorState, Loading } from "../../components/States";
import { FormError, FormSuccess } from "../../components/forms/FormNotice";
import { useLiveRefresh } from "../../core/data/liveRefresh";
import { TextBox } from "../../components/forms/TextBox";

export function LedgerPage() {
  const { t } = useTranslation();
  const { user } = useAuth();
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [branch, setBranch] = useState(String(user?.branch?.id || ""));
  const [page, setPage] = useState(1);
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ page: String(page) });
    if (start) params.set("start", start);
    if (end) params.set("end", end);
    if (branch) params.set("branch", branch);
    setData(null); setError("");
    api(`/api/v1/accounting/ledger/reports/?${params}`, { signal: controller.signal })
      .then(setData).catch(e => { if (e.name !== "AbortError") setError(e.message); });
    return () => controller.abort();
  }, [start, end, branch, page, revision]);
  const money = value => new Intl.NumberFormat(undefined, { style: "currency", currency: data?.currency || "KES" }).format(Number(value));
  return <>
    <h1>{t("reports")}</h1>
    <p>Sales count when supplied. Money received counts only after payment is confirmed.</p>
    <div className="filters">
      <label>From<input type="date" value={start} onChange={e => { setStart(e.target.value); setPage(1); }} /></label>
      <label>Through<input type="date" value={end} onChange={e => { setEnd(e.target.value); setPage(1); }} /></label>
      <label>Branch<select value={branch} onChange={e => { setBranch(e.target.value); setPage(1); }}>{user?.branches?.map(b => <option key={b.id} value={b.id}>{b.name}</option>)}</select></label>
    </div>
    {error ? <ErrorState message={error} retry={() => setRevision(x => x+1)} /> : !data ? <Loading /> : <>
      <p role="note">{data.basis} These reports do not claim a complete opening balance sheet.</p>
      <section className="accountingPanel"><h2>Profit and loss</h2><p>Gross profit is sales less the cost of what you sold. Net profit also subtracts operating expenses.</p><dl>{Object.entries({ revenue: "Sales and commission", cogs: "Cost of goods and services sold", gross_profit: "Gross profit", expenses: "Operating expenses", net_profit: "Net profit" }).map(([key, label]) => <div key={key}><dt>{label}</dt><dd>{money(data.profit_loss[key])}</dd></div>)}</dl></section>
      <section className="accountingPanel"><h2>Balance sheet</h2><dl>{Object.entries({ assets: "What the business owns and is owed", liabilities: "What the business owes", equity: "Owner's recorded capital", retained_earnings: "Accumulated profit", difference: "Balance check (should be zero)" }).map(([key, label]) => <div key={key}><dt>{label}</dt><dd>{money(data.balance_sheet[key])}</dd></div>)}</dl></section>
      <section className="accountingPanel"><h2>Cash movement</h2><p>Includes recorded cash, bank, mobile money and agency float. Internal exchanges cancel out.</p><p>Opening {money(data.cash_movement.opening)} · Change {money(data.cash_movement.net_movement)} · Closing {money(data.cash_movement.closing)}</p></section>
      <section className="accountingPanel"><h2>Trial balance</h2><div className="trendTable"><table><thead><tr><th>Account</th><th>Debit</th><th>Credit</th></tr></thead><tbody>{data.trial_balance.map(row => <tr key={row.account__code}><th scope="row">{row.account__code} {row.account__name}</th><td>{money(row.debit)}</td><td>{money(row.credit)}</td></tr>)}</tbody><tfoot><tr><th>Total</th><td>{money(data.debits)}</td><td>{money(data.credits)}</td></tr></tfoot></table></div></section>
      <section className="accountingPanel"><h2>Transactions behind these numbers</h2>{!data.journals.count && <p>No posted journals in this period.</p>}{data.journals.results.map(entry => <details key={entry.id}><summary>{entry.posting_date} · {entry.description}{entry.reversal_of ? " · Correction" : ""}</summary><p>Source: {entry.source_key}</p><table><thead><tr><th>Account</th><th>Debit</th><th>Credit</th></tr></thead><tbody>{entry.lines.map((line, i) => <tr key={i}><th scope="row">{line.name}</th><td>{money(line.debit)}</td><td>{money(line.credit)}</td></tr>)}</tbody></table></details>)}<Pager page={page} pages={Math.ceil(data.journals.count / 50)} count={data.journals.count} size={50} onPage={setPage} noun="transactions" /></section>
    </>}
  </>;
}

const EXPENSE_STATUS = { PAID: "Paid", PARTLY_PAID: "Partly paid", UNPAID: "Unpaid", CANCELLED: "Cancelled" };
const SHARE_WAYS = [
  { id: "INCOME", label: "By what each part earned in the last 30 days", hint: "A part that brings in more carries more of the cost." },
  { id: "EVEN", label: "Equally between the parts" },
  { id: "AMOUNTS", label: "I will enter each part's share" },
];

// Who an expense is for, in a business made of parts: one part, or shared between them (rent, electricity, a guard).
function ExpenseParts({ parts, amount, separateCash, value, onChange }) {
  const set = (changes) => onChange({ ...value, ...changes });
  const entered = parts.reduce((sum, part) => sum + (Number(value.amounts[part.key]) || 0), 0);
  const left = Math.round(((Number(amount) || 0) - entered) * 100) / 100;
  return <>
    <fieldset className="checkList">
      <legend>Which part of the business is it for?</legend>
      {parts.map((part) => <label key={part.key}><input type="radio" name="expense_for" checked={value.for === part.key}
        onChange={() => set({ for: part.key })} /> {part.name}</label>)}
      <label><input type="radio" name="expense_for" checked={value.for === "SHARED"} onChange={() => set({ for: "SHARED" })} /> Shared by
        {" "}{parts.map((part) => part.name).join(", ").replace(/, ([^,]*)$/, " and $1")}, such as rent or electricity</label>
    </fieldset>
    {value.for === "SHARED" && <fieldset className="shareWays">
      <legend>How is it shared?</legend>
      {SHARE_WAYS.map((way) => <label key={way.id} className="checkRow"><input type="radio" name="share_way" checked={value.how === way.id}
        onChange={() => set({ how: way.id })} /><span>{way.label}{way.hint && <small className="muted"> · {way.hint}</small>}</span></label>)}
    </fieldset>}
    {value.for === "SHARED" && value.how === "AMOUNTS" && <div className="shareAmounts">
        {parts.map((part) => <label key={part.key}>{part.name}'s share<input type="number" min="0" step="0.01" inputMode="decimal"
          value={value.amounts[part.key] ?? ""} onChange={(e) => set({ amounts: { ...value.amounts, [part.key]: e.target.value } })} /></label>)}
        <p className={left ? "formWarning" : "muted"} role="status">{left > 0 ? `${businessCurrency()} ${left.toFixed(2)} still to share.`
          : left < 0 ? `The shares are ${businessCurrency()} ${(-left).toFixed(2)} more than the expense.` : "The shares make the whole amount."}</p>
      </div>}
    {value.for === "SHARED" && <p className="muted">Profit is worked out on the whole business; each part's share shows what this cost takes from its contribution.</p>}
    {value.for === "SHARED" && separateCash && <label>Drawer<select value={value.payer} onChange={(e) => set({ payer: e.target.value })}>
      {parts.map((part) => <option key={part.key} value={part.key}>{part.name}</option>)}</select></label>}
  </>;
}

const twoDp = (value) => Number(value || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const paidTime = (value) => new Date(value).toLocaleString("en-KE", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
// Left as it was, the time is the moment the server records it; changed, it is sent as typed, in the business's time.
const paidAt = (values) => (values.paid_at && values.paid_at !== values.paid_at_shown ? { paid_at: values.paid_at } : {});

// Where the money for a cost came from: the drawer, till or bank, the M-Pesa agency's float or cash (through the open
// shift), or an investment account, the business's or your own. The place chosen goes down by the amount.
function PaidFrom({ funds, agency }) {
  const business = funds.filter((f) => f.holder !== "OWN"), own = funds.filter((f) => f.holder === "OWN");
  return <label>Paid from<select name="payment_method">
    <optgroup label="The business's money">
      <option value="CASH">Cash drawer</option><option value="MPESA">Lipa na M-Pesa (till)</option><option value="BANK">Bank</option>
      <option value="OTHER">Other confirmed payment</option>
    </optgroup>
    {agency && <optgroup label="M-Pesa agency (today's open shift)">
      <option value="AGENCY_FLOAT">M-Pesa float</option><option value="AGENCY_CASH">Agency cash drawer</option>
    </optgroup>}
    {business.length > 0 && <optgroup label="The business's account">
      {business.map((f) => <option key={f.id} value={`INVESTMENT:${f.id}`}>{f.name} ({twoDp(f.shop_value)} in it)</option>)}
    </optgroup>}
    {own.length > 0 && <optgroup label="Your own account (your money put into the business)">
      {own.map((f) => <option key={f.id} value={`INVESTMENT:${f.id}`}>{f.name} ({twoDp(f.owner_value)} in it)</option>)}
    </optgroup>}
  </select></label>;
}

// When the money was paid out: now, unless changed.
function PaidAt() {
  const [shown] = useState(businessNow);
  return <><label>Paid at<input name="paid_at" type="datetime-local" defaultValue={shown} /></label>
    <input type="hidden" name="paid_at_shown" value={shown} /></>;
}

export function ExpensesPage() {
  const { user: viewer } = useAuth();
  const parts = businessParts(viewer?.organization);
  const sharing = hasParts(viewer?.organization);
  const partName = (key) => parts.find((part) => part.key === key)?.name || key;
  const freshFor = () => ({ for: parts[0].key, how: "INCOME", amounts: {}, payer: parts[0].key });
  const [expenseFor, setExpenseFor] = useState(freshFor);
  const [amount, setAmount] = useState("");
  const { t } = useTranslation();
  const [rows, setRows] = useState([]), [categories, setCategories] = useState([]);
  const [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const [paid, setPaid] = useState(true);
  const [key, setKey] = useState(() => crypto.randomUUID());
  const [action, setAction] = useState(null);
  const [notice, setNotice] = useState(null);
  // Investment accounts a cost can be paid from: the business's (its money) and the owner's own (their money put into
  // the business to pay it) (2026-11-29 and 2026-12-01, owner). Only those allowed to take money out of investments
  // see them; for anyone else the list stays empty.
  const [funds, setFunds] = useState([]);
  useEffect(() => {
    api('/api/v1/accounting/investments/').then((data) => setFunds((data.investments || []).filter((i) => Number(i.holder === "OWN" ? i.owner_value : i.shop_value) > 0)))
      .catch(() => setFunds([]));
  }, []);
  const agency = Boolean(viewer?.organization?.enabled_modules?.includes("mpesa"));
  const shownExpenses = usePages(rows, { size: 20 });
  const load = async () => {
    const [expenses, groups] = await Promise.all([api('/api/v1/accounting/expenses/'), api('/api/v1/accounting/categories/')]);
    setRows(expenses); setCategories(groups);
  };
  // A load stopped by the workspace locking (423) is not a failed expense: the list loads again on unlock.
  useEffect(() => { load().catch(e => { if (e.status !== 423) setError(e.message); }); }, []);
  useLiveRefresh(load);
  const submit = async e => {
    e.preventDefault(); if (busy) return;
    const form = e.currentTarget, values = Object.fromEntries(new FormData(form));
    setBusy(true); setError("");
    try {
      let category = categories.find(c => c.name.toLowerCase() === values.category_name.trim().toLowerCase());
      if (!category) category = await api('/api/v1/accounting/categories/', { method: 'POST', body: JSON.stringify({ name: values.category_name.trim() }) });
      const shared = sharing && expenseFor.for === "SHARED";
      const unit = !sharing ? values.business_unit || 'SHOP' : shared ? expenseFor.payer : expenseFor.for;
      const [method, fund] = String(values.payment_method || 'CASH').split(':');
      await api('/api/v1/accounting/expenses/', { method: 'POST', body: JSON.stringify({ category: category.id, business_unit: unit,
        payment_method: method, ...(fund ? { investment_id: Number(fund) } : {}), ...(paid ? paidAt(values) : {}),
        amount: values.amount, description: values.description, idempotency_key: key, paid,
        incurred_on: values.incurred_on || null, due_date: paid ? null : values.due_date || null,
        ...(shared ? { split: expenseFor.how, shares: expenseFor.how === "AMOUNTS" ? expenseFor.amounts : {} } : {}) }) });
      setKey(crypto.randomUUID()); form.reset(); setPaid(true); setAmount(""); setExpenseFor(freshFor()); await load();
    } catch (err) { setError(err.message); } finally { setBusy(false); }
  };
  const act = async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    setBusy(true); setNotice(null);
    try {
      if (action.kind === "pay") {
        const [method, fund] = String(values.payment_method || 'CASH').split(':');
        await api(`/api/v1/accounting/expenses/${action.row.id}/pay/`, { method: 'POST', body: JSON.stringify({ amount: values.amount, payment_method: method,
          ...(fund ? { investment_id: Number(fund) } : {}), ...paidAt(values), idempotency_key: action.key }) });
        setNotice({ kind: "success", text: `Payment recorded for ${action.row.description}.` });
      } else {
        await api(`/api/v1/accounting/expenses/${action.row.id}/cancel/`, { method: 'POST', body: JSON.stringify({ reason: values.reason }) });
        setNotice({ kind: "success", text: `${action.row.description} was cancelled and no longer counts.` });
      }
      setAction(null); await load();
    } catch (err) { setNotice({ kind: "error", text: err.message }); } finally { setBusy(false); }
  };
  const owed = rows.filter(r => r.status === 'UNPAID' || r.status === 'PARTLY_PAID').reduce((sum, r) => sum + Number(r.outstanding), 0);
  return <><h1>{t("expenses")}</h1>
    <p>Record running costs such as rent, wages, electricity or transport, paid now or owed. An expense counts once, in the period it relates to. Stock you buy to sell is recorded through Receive stock, not here.</p>
    <form onSubmit={submit}>
    <label>What was it for?<TextBox name="description" required maxLength="160" /></label>
    <label>Category<TextBox name="category_name" list="expense-categories" required maxLength="120" placeholder="Rent, transport, electricity…" /></label><datalist id="expense-categories">{categories.map(c => <option key={c.id} value={c.name} />)}</datalist>
    <label>Amount<input name="amount" type="number" min="0.01" step="0.01" required value={amount} onChange={(e) => setAmount(e.target.value)} /></label>
    <label>Period<input name="incurred_on" type="date" defaultValue={businessToday()} /></label>
    {sharing ? <ExpenseParts parts={parts} amount={amount} separateCash={viewer?.organization?.money_mode === "SEPARATE_CASH"} value={expenseFor} onChange={setExpenseFor} />
      : <input type="hidden" name="business_unit" value={parts[0].key} />}
    <fieldset className="checkList"><legend>Has it been paid?</legend>
      <label><input type="radio" name="paid_choice" checked={paid} onChange={() => setPaid(true)} /> Yes, paid now</label>
      <label><input type="radio" name="paid_choice" checked={!paid} onChange={() => setPaid(false)} /> No, to be paid later</label>
    </fieldset>
    {paid ? <><PaidFrom funds={funds} agency={agency} /><PaidAt /></>
      : <label>Due date (optional)<input name="due_date" type="date" /></label>}
    <button disabled={busy}>{busy ? 'Recording…' : 'Record expense'}</button><FormError title="Could not record the expense." message={error} /></form>
    <h2>Recorded expenses</h2>
    {owed > 0 && <p><strong>Unpaid bills: {businessCurrency()} {owed.toFixed(2)}</strong></p>}
    {!rows.length ? <p>No expenses recorded yet.</p> : <div className="tableWrap"><table>
      <thead><tr><th>Date</th><th>Expense</th><th>Amount</th><th>Paid</th><th>Still owed</th><th>Status</th><th>Actions</th></tr></thead>
      <tbody>{shownExpenses.rows.map(row => <tr key={row.id}>
        <td>{row.incurred_on}</td><td>{row.description}<br /><small className="muted">{row.category}
          {row.paid_from ? ` · paid from ${row.paid_from}${row.paid_at ? `, ${paidTime(row.paid_at)}` : ""}` : ""}
          {sharing && (Object.keys(row.shares || {}).length > 1
            ? ` · shared: ${Object.entries(row.shares).map(([part, share]) => `${partName(part)} ${Number(share).toLocaleString()}`).join(" · ")}`
            : ` · ${partName(row.business_unit)}`)}</small></td>
        <td>{Number(row.amount).toFixed(2)}</td><td>{Number(row.paid).toFixed(2)}</td><td>{Number(row.outstanding).toFixed(2)}{row.due_date ? <><br /><small className="muted">due {row.due_date}</small></> : null}</td>
        <td>{EXPENSE_STATUS[row.status] || row.status}</td>
        <td>{row.status !== 'CANCELLED' && <>
          {Number(row.outstanding) > 0 && <button type="button" onClick={() => { setNotice(null); setAction({ kind: "pay", row, key: crypto.randomUUID() }); }}>Pay</button>}
          <button type="button" className="secondary" onClick={() => { setNotice(null); setAction({ kind: "cancel", row }); }}>Cancel</button>
        </>}</td>
      </tr>)}</tbody></table></div>}
    <Pager {...shownExpenses} noun="expenses" />
    {action && <form className="formCard" onSubmit={act}>
      <h3>{action.kind === "pay" ? `Pay: ${action.row.description}` : `Cancel: ${action.row.description}`}</h3>
      {action.kind === "pay" ? <>
        <label>Amount<input name="amount" type="number" min="0.01" step="0.01" max={action.row.outstanding} defaultValue={action.row.outstanding} required /></label>
        <PaidFrom funds={funds} agency={agency} /><PaidAt />
      </> : <label>Why cancel it?<TextBox name="reason" required maxLength="200" placeholder="e.g. recorded twice" /></label>}
      <button disabled={busy}>{action.kind === "pay" ? "Record payment" : "Cancel expense"}</button>
      <button type="button" className="secondary" onClick={() => setAction(null)}>Close</button>
    </form>}
    {notice && (notice.kind === "error" ? <FormError title="Could not complete that." message={notice.text} /> : <FormSuccess message={notice.text} />)}
  </>;
}
