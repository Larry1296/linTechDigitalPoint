import { BusinessWorth } from "../admin/BusinessWorth";
import { Pager, usePages } from "../../components/Pager";
import { NotInvested } from "./NotInvested";
import { BusinessStatement } from "./BusinessStatement";
import { CommissionReminder } from "./InvestmentReminder";
import { FundCheckForm, FundCheckHistory, FundCheckLine, FundCheckReminder } from "./FundCheck";
import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../../core/api/client";
import { useAuth } from "../../core/auth/AuthContext";
import { businessCurrency } from "../../core/organization/presentation";
import { businessParts } from "../../core/organization/MoneyModeChoice";
import { askForm, confirmAction } from "../../core/ui/alerts";
import { Empty, ErrorState, Loading } from "../../components/States";
import { FormField } from "../../components/forms/FormField";
import { FormError } from "../../components/forms/FormNotice";
import { takenWords, useMoneyToSpend } from "./moneyToSpend";
import { useLiveRefresh } from "../../core/data/liveRefresh";
import { InterestCalculator } from "./InterestCalculator";
import { InvestmentAnalysis } from "./InvestmentAnalysis";

// Each time money goes in or comes out, the owner says whose it is. The business's money comes from (or goes back to)
// one of its places and is still the business's while it is in the investment, so its money and figures stay as they
// are. The owner's own money never touches the business. All the interest is the business's profit.
const OWNER = "OWNER";
const BUSINESS = "BUSINESS";
// Your own money put into the business: it goes into the business's account and becomes the business's money.
const CAPITAL = "CAPITAL";
const TAKEN = "TAKEN"; // the business's money taken out for the owner themselves
// Whose account an investment is: the business's (everything sold goes there, cost of goods and profit) or the owner's own
// (only what the owner moves there or puts in from their pocket).
const BUSINESS_ACCOUNT = "BUSINESS";
const OWN_ACCOUNT = "OWN";
const isOwn = (investment) => investment.holder === OWN_ACCOUNT;
const PLACES = [["MPESA", "Lipa na M-Pesa till"], ["CASH", "Cash drawer"], ["BANK", "Bank"], ["OTHER", "Other money"]];
// Money taken out can also top up the M-Pesa agency's float at once, so it is never left in the till as not invested yet.
const FLOAT = "AGENCY_FLOAT";
const placeName = (key) => (key === FLOAT ? "M-Pesa agency's float" : key === CAPITAL ? "your own money put in" : PLACES.find(([value]) => value === key)?.[1] || key).toLowerCase();
// What CIC takes besides the amount (CHARGES in investments.py); it can be changed on the form.
const WITHDRAWAL_CHARGE = { PHONE: "13", INSTANT: "100" };
const KIND = { DEPOSIT: "Put in", WITHDRAWAL: "Taken out", INTEREST: "Interest", FEE: "Fees or loss" };
const money = (value) => `${businessCurrency()} ${Number(value || 0).toLocaleString()}`;

// What the business's money is: what the goods sold had cost (it buys the stock again, with the money the business
// started with) and the profit, with the interest in it. The two add up to the figure above them.
export function MoneySplit({ split, interest }) {
  if (!split || Number(split.cost) + Number(split.profit) <= 0.004) return null;
  return <small className="notInvestedSplit moneySplit">
    <span>Cost of goods <b>{money(split.cost)}</b> · buys the stock again</span>
    <span>Profit <b>{money(split.profit)}</b>{Number(interest) > 0.004 ? ` · with ${money(interest)} interest` : ""}</span>
  </small>;
}

// The business's money that is invested or can be invested: its money in investments, what its drawer, till and bank
// hold, and M-Pesa commission still in the agency. The agency's own cash and float run the agency and cannot be
// invested, so they are on the dashboard only (owner 2026-12-02).
function BusinessMoneyToInvest({ figures, money }) {
  const parts = [[figures.in_investments, "invested"], [figures.in_places, "in the drawer, till and bank, not invested yet"],
    [figures.commission, "M-Pesa commission still in the agency"]].filter(([amount]) => Math.abs(Number(amount)) > 0.004);
  return <article aria-label="The business's money, invested or to invest">
    <span>The business's money, invested or to invest</span><strong>{money(figures.total)}</strong>
    <small>{parts.length ? parts.map(([amount, where]) => `${money(amount)} ${where}`).join(" + ") : "Nothing yet"}. The M-Pesa agency's float and cash are not here: they run the agency.</small>
  </article>;
}

// Where the business's money in its investments came from, line by line, so the owner sees it at a glance: each part's
// money put in (the shop's sales, services, the M-Pesa agency's commission) and the interest the investments earned.
// The shop's money is split, at its own figures since it started, into what the goods it sold had cost (the money that
// buys the stock again) and the gross profit on them. The lines add up to the business's money above them.
// The interest building up on the business's money since the last statement (2026-12-11, owner: "add the december so
// far line under interest earned"): each account's estimate, the business's share of it by the business's money in it.
// Only an estimate: it is not in the total above until the fund pays it at the month end.
export function businessInterestSoFar(investments = []) {
  const rows = investments.filter((i) => i.estimate && Number(i.value) > 0 && Number(i.shop_value) > 0);
  if (!rows.length) return null;
  const amount = rows.reduce((sum, i) => sum + Number(i.estimate.net) * Math.min(Number(i.shop_value) / Number(i.value), 1), 0);
  const since = rows.map((i) => String(i.estimate.since).slice(0, 10)).sort()[0];
  const now = new Date(`${today()}T12:00:00`);
  const lastMonthEnd = new Date(now.getFullYear(), now.getMonth(), 0).toLocaleDateString("en-CA");
  const monthEnd = new Date(now.getFullYear(), now.getMonth() + 1, 0);
  const fund = rows.find((i) => i.fund?.short)?.fund.short;
  return { amount: Math.round(amount * 100) / 100,
    label: since >= lastMonthEnd ? `${now.toLocaleDateString("en-GB", { month: "long" })} so far`
      : `Since ${new Date(`${since}T12:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" })}`,
    paid: `${fund || "The fund"} pays it on ${monthEnd.toLocaleDateString("en-GB", { day: "numeric", month: "short" })}` };
}

function BusinessSources({ total, breakdown, soFar }) {
  if (!breakdown) return null;
  return (
    <section className="investSources" aria-label="Where the business's money came from">
      <header>
        <h2>Where the business's money came from</h2>
        <strong>{money(total)}</strong>
      </header>
      <div className="investParts">
        {breakdown.parts.map((part) => <SourcePart key={part.unit} title={part.label} amount={part.amount} cost={part.cost} profit={part.profit}
          margin={part.margin} made={part.made} madeTitle={part.made_title} />)}
        <SourcePart title="Interest earned" amount={breakdown.interest} cost={0} profit={breakdown.interest} made={breakdown.interest_made}
          madeTitle="Interest by month and account, after fees"
          note={soFar && Number(soFar.amount) > 0 && <p className="investHint"><b>{soFar.label}: {money(soFar.amount)}</b>
            <small> · an estimate, after tax, not in the total yet; {soFar.paid}</small></p>} />
      </div>
    </section>
  );
}

// One part's money: its cost of goods and profit, and what made the profit, folded until asked for.
function SourcePart({ title, amount, cost, profit, margin, made = [], madeTitle, note }) {
  const sold = made.some((line) => line.sold != null);
  const counted = made.some((line) => line.quantity != null);
  const number = (value) => Number(value).toLocaleString(undefined, { maximumFractionDigits: 3 });
  return (
    <article className="investPart">
      <header><h3>{title}</h3><strong>{money(amount)}</strong></header>
      {profit != null && <dl className="investPartSplit">
        <div><dt>Cost of goods</dt><dd>{money(cost)}</dd></div>
        <div><dt>Profit{margin != null && Number(cost) > 0 ? <small> · {Number(margin)}%</small> : null}</dt><dd>{money(profit)}</dd></div>
      </dl>}
      {note}
      {made.length > 0 && <details className="investMade">
        <summary>What made the profit</summary>
        <table>
          <caption>{madeTitle}</caption>
          <thead><tr><th>{sold ? "Item" : "For"}</th>{counted && <th>{sold ? "Sold" : "Phones"}</th>}{sold && <th>Sold for</th>}{sold && <th>Cost</th>}<th>Profit</th></tr></thead>
          <tbody>{made.map((line) => <tr key={line.name}>
            <td>{line.name}</td>{counted && <td>{line.quantity != null ? number(line.quantity) : ""}</td>}
            {sold && <td>{money(line.sold)}</td>}{sold && <td>{money(line.cost)}</td>}<td>{money(line.profit)}</td>
          </tr>)}</tbody>
        </table>
      </details>}
    </article>
  );
}
const date = (value) => (value ? new Date(`${String(value).slice(0, 10)}T12:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "—");
const today = () => new Date().toLocaleDateString("en-CA");
const percent = (value) => `${Number(value).toLocaleString(undefined, { maximumFractionDigits: 3 })}%`;

// The fund an account's name points to, as the server guesses it: "CIC MMF" follows CIC's shilling money market fund,
// "KCB MMF" KCB's; a dollar, equity or other fund of the same manager follows none.
const NOT_THE_MMF = ["dollar", "usd", "equity", "fixed", "balanced", "wealth", "global", "bond"];
export const guessFund = (name, funds) => {
  const words = String(name || "").toLowerCase().replace(/-/g, " ").split(/\s+/);
  if (words.some((w) => NOT_THE_MMF.includes(w))) return "";
  return funds.find((f) => String(f.short || "").toLowerCase().split(/\s+/).every((w) => words.includes(w)))?.code || "";
};

// How risky the kind of investment is: a money market fund is low risk, shares high.
function Risk({ kind }) {
  if (!kind) return null;
  return (
    <p className="investRisk">
      <span className={`investRiskBadge risk${kind.risk ?? 0}`}>{kind.risk_label} risk{kind.risk ? ` · ${kind.risk} of 5` : ""}</span>
      {" "}{kind.label}: {kind.risk_note}
    </p>
  );
}

// Where the money goes: a fund the app follows (its rate comes in by itself) or another account whose rate is typed in.
function NewInvestmentForm({ funds, kinds, thenAdd, holder: startHolder = BUSINESS_ACCOUNT, onSaved, onCancel }) {
  const [holder, setHolder] = useState(startHolder);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [name, setName] = useState("");
  const [fund, setFund] = useState(null); // null until chosen: follows the name
  const [kind, setKind] = useState("MMF");
  const chosen = fund ?? guessFund(name, funds);
  const followed = funds.find((f) => f.code === chosen);
  const risk = followed ? followed.kind : kinds.find((k) => k.code === kind);
  const pick = (code) => {
    setFund(code);
    const picked = funds.find((f) => f.code === code);
    if (picked && (!name || funds.some((f) => name === `${f.short} MMF`))) setName(`${picked.short} MMF`);
  };
  const submit = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const values = Object.fromEntries(new FormData(event.currentTarget));
      const row = await api("/api/v1/accounting/investments/", { method: "POST",
        body: JSON.stringify({ ...values, holder, fund: chosen, kind: chosen ? "MMF" : kind, annual_rate: chosen ? null : values.annual_rate || null }) });
      await onSaved(row);
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };
  return (
    <form className="formCard investForm" onSubmit={(event) => void submit(event)} aria-label="New investment">
      <h2>{thenAdd ? "Add money to a new investment" : "Add an investment account"}</h2>
      <fieldset disabled={busy} className="loanFields">
        <fieldset className="investWhose">
          <legend>Whose account</legend>
          <label><input type="radio" name="holder-choice" checked={holder === BUSINESS_ACCOUNT} onChange={() => setHolder(BUSINESS_ACCOUNT)} /> The business's</label>
          <label><input type="radio" name="holder-choice" checked={holder === OWN_ACCOUNT} onChange={() => setHolder(OWN_ACCOUNT)} /> My own</label>
        </fieldset>
        <FormField label="Fund">
          <select value={chosen} onChange={(event) => pick(event.target.value)}>
            {funds.map((f) => <option key={f.code} value={f.code}>
              {f.name}{f.annual_rate != null ? ` · ${percent(f.annual_rate)} a year now` : ""}</option>)}
            <option value="">Other (enter the rate)</option>
          </select>
        </FormField>
        <FormField label="Account name" name="name" required minLength={2} maxLength={120} placeholder="e.g. CIC MMF"
          autoComplete="off" value={name} onChange={(event) => setName(event.target.value)} />
        {!chosen && <FormField label="Kind">
          <select value={kind} onChange={(event) => setKind(event.target.value)}>
            {kinds.map((k) => <option key={k.code} value={k.code}>{k.label}</option>)}
          </select>
        </FormField>}
        <FormField label="Account number" name="account_number" maxLength={60} autoComplete="off" placeholder="Optional" />
        {!chosen && <FormField label="Yearly rate (%)" name="annual_rate" type="number" min="0" max="100" step="0.001" placeholder="e.g. 13.25" />}
        <FormField label="Withholding tax (%)" name="tax_rate" type="number" min="0" max="100" step="0.01" defaultValue="15" required />
        <FormField label="Note" name="notes" maxLength={500} autoComplete="off" placeholder="Optional" />
      </fieldset>
      <Risk kind={risk} />
      {followed && <p className="investHint">{followed.short}'s rate is read from its website every day.</p>}
      <div className="actionRow">
        <button disabled={busy}>{thenAdd ? "Next: the amount" : "Add account"}</button>
        <button type="button" className="secondary" onClick={onCancel}>Cancel</button>
      </div>
      <FormError title="Could not add the account." message={error} />
    </form>
  );
}

// Money put in (2026-12-09, owner: "when i am investing it asks me whether the business money is in the amount whether
// to include it or not for all the accounts and clearly asks where i want to invest among the accounts"). First which
// account it goes into, then, when the drawer, till or bank hold money sold and not invested yet, whether that money is
// in the amount. Yes into the business's account: it is the business's money (more is your own put into the business).
// Yes into your own account: you take it out of the business (profit stays as it is). No: all of it is your own money.
function PutInForm({ investments, start, places = [], toSpend = 0, onNew, onSaved, onCancel }) {
  const [target, setTarget] = useState(start != null ? String(start) : "");
  const account = investments.find((i) => String(i.id) === target);
  const own = account ? isOwn(account) : false;
  // With an account of your own, money from sales goes in only by "Invest what was sold", which splits it.
  const split = investments.some(isOwn);
  const holding = split ? [] : places.filter((p) => Number(p.expected) > 0);
  const waiting = holding.reduce((sum, p) => sum + Number(p.expected), 0);
  if (split) toSpend = 0;
  const where = holding.map((p) => `${p.label.toLowerCase()} ${money(p.expected)}`).join(", ");
  const [included, setIncluded] = useState(waiting > 0 || toSpend > 0 ? "" : "NO");
  const yes = included === "YES";
  const [amount, setAmount] = useState("");
  const over = Math.max(Number(amount || 0) - (yes ? waiting : 0), 0);
  // Above what was sold, money taken out and not spent goes back in before any of your own.
  const back = yes ? Math.min(over, toSpend) : 0;
  const extra = Math.round((over - back) * 100) / 100;
  // Less than all of it was sent (people send round amounts): the owner says the rest is still in the drawer, till or bank.
  const rest = yes && Number(amount) > 0 ? Math.max(Math.round((waiting - Number(amount)) * 100) / 100, 0) : 0;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const include = (next) => {
    setIncluded(next);
    if (next === "YES" && Number(amount || 0) < waiting) setAmount(String(waiting));
  };
  // What the amount is, in a plain sum, once the account and the answer are known.
  const sum = !account || !included || !(Number(amount) > 0) ? null
    : rest > 0 ? <><b>{money(amount)}</b> of the business's money{own ? ", taken by you," : ""} goes into {account.name}; {money(rest)} stays not invested yet.</>
    : yes ? <>{money(waiting + back)} the business's money{own ? ", taken by you" : ""}{back > 0.004 && ` (${money(back)} of it taken out before and not spent)`}{extra > 0.004 && <> + {money(extra)} your own money</>} = <b>{money(amount)}</b>,
        all {own ? "your own money" : "the business's money"} in {account.name}.
        {own && " The profit stays as it is, and the business has that much less money."}</>
    : own ? <><b>{money(amount)}</b> of your own money in {account.name}: nothing in the business changes.
        {waiting > 0 && ` The ${money(waiting)} stays not invested yet.`}</>
    : <><b>{money(amount)}</b> of your own money put into the business, in {account.name}: it becomes the business's money.
        {waiting > 0 && ` The ${money(waiting)} stays not invested yet.`}</>;
  const submit = async (event) => {
    event.preventDefault();
    if (!account) { setError("Choose the account the money goes into."); return; }
    if (!included) { setError("Say whether the business's money is in this amount."); return; }
    const values = Object.fromEntries(new FormData(event.currentTarget));
    const title = `Put ${money(values.amount)} into ${account.name}?`;
    const text = yes
      ? rest > 0 ? `All of it is the business's money${own ? ", taken by you into your own account" : ""}. The other ${money(rest)} was not sent: it stays in the drawer, till or bank.`
      : `${money(waiting + back)} of it is the business's money (${[where, back > 0.004 && `${money(back)} taken out before and not spent`].filter(Boolean).join(", ")})${own ? ", taken by you into your own account" : ""}`
        + (extra > 0.004 ? ` and ${money(extra)} is your own money${own ? "" : " put into the business"}.` : ".")
      : own ? "All of it is your own money: nothing in the business changes." : "All of it is your own money, put into the business: it becomes the business's money.";
    if (!(await confirmAction({ title, text, confirmButtonText: "Record money added" }))) return;
    setBusy(true);
    setError("");
    try {
      await api(`/api/v1/accounting/investments/${account.id}/move/`, { method: "POST",
        body: JSON.stringify({ amount: values.amount, occurred_on: values.occurred_on, reference: values.reference, note: values.note, kind: "DEPOSIT",
          source: own ? OWNER : CAPITAL, with_business: yes, rest_stays: rest > 0, idempotency_key: crypto.randomUUID() }) });
      await onSaved();
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };
  return (
    <form className="loanRepay investForm formCard" onSubmit={(event) => void submit(event)} aria-label="Add money">
      <fieldset disabled={busy} className="loanFields">
        <fieldset className="investWhose">
          <legend>Which account does it go into?</legend>
          {investments.map((i) => (
            <label key={i.id} className="investChoice">
              <input type="radio" name="account" checked={target === String(i.id)} onChange={() => setTarget(String(i.id))} />
              <span><b>{i.name}</b> · {isOwn(i) ? "your own account" : "the business's account"} · {money(i.estimate?.value ?? i.value)} now</span>
            </label>))}
          {onNew && <button type="button" className="linkButton" onClick={onNew}>A new account</button>}
        </fieldset>
        {split && <p className="investHint">For money from sales, use “Invest what was sold”: it sends the cost of the goods to the business's account and the profit to yours.</p>}
        {(waiting > 0 || toSpend > 0) && <fieldset className="investWhose">
          <legend>Is the business's money in this amount?</legend>
          {waiting > 0 && <p className="investHint">Sold and not invested yet: <b>{money(waiting)}</b> ({where}).</p>}
          {toSpend > 0 && <p className="investHint">Taken out to spend and not spent: <b>{money(toSpend)}</b>. It stays out unless the amount covers it too.</p>}
          <label><input type="radio" name="included" checked={yes} onChange={() => include("YES")} /> {waiting > 0 ? `Yes, the ${money(waiting)} is in it` : "Yes, money taken out and not spent is going back"}</label>
          <label><input type="radio" name="included" checked={included === "NO"} onChange={() => include("NO")} /> No, it is all my own money</label>
        </fieldset>}
        <FormField label={`Amount sent (${businessCurrency()})`} name="amount" type="number" min="0.01" step="0.01"
          value={amount} onChange={(event) => setAmount(event.target.value)} required />
        {rest > 0 && <label className="checkRow"><input type="checkbox" required />
          The other {money(rest)} was not sent: it is still in the drawer, till or bank</label>}
        <FormField label="Date" name="occurred_on" type="date" max={today()} defaultValue={today()} required />
        <FormField label="Reference" name="reference" maxLength={120} autoComplete="off" placeholder="Optional" />
        <FormField label="Note" name="note" maxLength={500} autoComplete="off" placeholder="Optional" />
        {sum && <p className="investHint">{sum}</p>}
      </fieldset>
      <div className="actionRow">
        <button disabled={busy}>Record money added</button>
        <button type="button" className="secondary" onClick={onCancel}>Cancel</button>
      </div>
      <FormError title="Could not record it." message={error} />
    </form>
  );
}

// "Take money out" (2026-12-11, owner: one button for the page, which lists every account to choose the one the money
// comes out of). Then the account's own form: whose money, where it goes and how. ``need`` comes from a cost bigger than
// the money in hand: {amount, place, unit}; the money then goes into the business, to that place.
function TakeOutForm({ investments, need, onSaved, onCancel }) {
  const holding = investments.filter((i) => Number(i.value) > 0.004);
  const fits = (i) => Number(i.shop_value) >= Number(need?.amount || 0) || Number(i.owner_value) >= Number(need?.amount || 0);
  const first = need ? holding.find(fits) || holding[0] : holding.length === 1 ? holding[0] : null;
  const [target, setTarget] = useState(first ? String(first.id) : "");
  const account = holding.find((i) => String(i.id) === target);
  // For a cost: the business's money when the account holds enough of it, else your own money into the business.
  const preset = need && account ? { amount: String(need.amount), place: need.place, unit: need.unit,
    whose: Number(account.shop_value) >= Number(need.amount) ? BUSINESS : Number(account.owner_value) > 0.004 ? CAPITAL : BUSINESS } : undefined;
  return (
    <section className="formCard investForm" aria-label="Take money out">
      <h2>Take money out</h2>
      {need && <p className="investHint">To pay a cost: <b>{money(need.amount)}</b> into the {placeName(need.place)}.</p>}
      {!holding.length ? <p className="muted">No account holds any money.</p> : <fieldset className="investWhose">
        <legend>Which account does it come out of?</legend>
        {holding.map((i) => (
          <label key={i.id} className="investChoice">
            <input type="radio" name="from-account" checked={target === String(i.id)} onChange={() => setTarget(String(i.id))} />
            <span><b>{i.name}</b> · {isOwn(i) ? "your own account" : "the business's account"} · {money(i.value)} in it
              {Number(i.shop_value) > 0.004 && Number(i.owner_value) > 0.004 && ` (business's ${money(i.shop_value)}, your own ${money(i.owner_value)})`}</span>
          </label>))}
      </fieldset>}
      {account ? <MoveForm key={account.id} investment={account} kind="WITHDRAWAL" preset={preset} onCancel={onCancel} onSaved={onSaved} />
        : <div className="actionRow"><button type="button" className="secondary" onClick={onCancel}>Cancel</button></div>}
    </section>
  );
}

// Money put in or taken out, and whose it is: the business's (from or back to one of its places) or the owner's own.
function MoveForm({ investment, kind, preset, places = [], onSaved, onCancel }) {
  const { user } = useAuth();
  const parts = businessParts(user?.organization);
  const putIn = kind === "DEPOSIT";
  const ownAccount = isOwn(investment) && Number(investment.shop_value) <= 0;
  // The business's account holds only the business's money: what goes in is from its drawer, till and bank, or your
  // own money put into the business. Your own money is taken out of it only where some is still in it (from before).
  const businessAccount = !isOwn(investment);
  const ownIn = Number(investment.owner_value) > 0.004;
  const [whose, setWhose] = useState(preset?.whose ?? (ownAccount ? OWNER : putIn || Number(investment.shop_value) > 0 ? BUSINESS : OWNER));
  const forMe = whose === TAKEN;  // the business's money taken out for the owner: it leaves the business
  const business = whose === BUSINESS;
  // Your own money taken out into the business's drawer, till or bank (2026-12-11, owner): to pay a cost bigger than the
  // money in hand. It becomes your own money put into the business.
  const intoBusiness = !putIn && whose === CAPITAL;
  const toPlace = business || intoBusiness;
  const hasAgency = parts.some((each) => each.key === "MPESA");
  const holds = business || forMe ? investment.shop_value : investment.owner_value;
  const [amount, setAmount] = useState(preset?.amount ?? (putIn ? "" : String(Math.max(Number(holds) || 0, 0))));
  // Money taken out into the business is to be spent from a place, or goes straight into the agency's float.
  const [drawer, setPlace] = useState(preset?.place || "MPESA");
  const [float, setFloat] = useState(false);
  const place = !putIn && float ? FLOAT : drawer;
  const [part, setPart] = useState(preset?.unit || parts[0]?.key);
  // The business's money put in is all of it: everything the drawer, till and bank hold that was not invested yet goes
  // in together, whichever place it is sent from, so it is never less than that (2026-11-18, owner).
  const holding = business && putIn ? places.filter((p) => Number(p.expected) > 0) : [];
  const least = holding.reduce((sum, p) => sum + Number(p.expected), 0);
  useEffect(() => { if (least > 0) setAmount((now) => (Number(now) < least ? String(least) : now)); }, [least]);
  // Money taken out: standard to the bank (free), standard to the mobile phone, or instant (straight away), the last two
  // for a charge that leaves the fund too (2026-12-17, owner: to the phone costs 13).
  const [speed, setSpeed] = useState("");
  const [charge, setCharge] = useState("");
  const charged = !putIn && speed in WITHDRAWAL_CHARGE;
  const how = (next) => { setSpeed(next); setCharge(WITHDRAWAL_CHARGE[next] ?? ""); };
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const ofBusiness = (each) => each === BUSINESS || each === TAKEN;
  const choose = (next, toFloat = false) => {
    setWhose(next);
    setFloat(toFloat);
    // The amount typed stays unless the money is now someone else's.
    if (!putIn && preset?.amount == null && ofBusiness(next) !== ofBusiness(whose)) setAmount(String(Math.max(Number(ofBusiness(next) ? investment.shop_value : investment.owner_value) || 0, 0)));
  };
  const submit = async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    const sum = money(values.amount);
    const title = business
      ? (putIn ? `Move ${sum} of the business's money from the ${placeName(place)} into ${investment.name}?` : `Take ${sum} of the business's money out of ${investment.name} into the ${placeName(place)}?`)
      : forMe ? `Take ${sum} of the business's money out of ${investment.name} for yourself?`
      : intoBusiness ? `Take ${sum} of your own money out of ${investment.name} into the business's ${placeName(place)}?`
      : whose === CAPITAL ? `Put ${sum} of your own money into the business, in ${investment.name}?`
      : (putIn ? `Add ${sum} of your own money to ${investment.name}?` : `Take ${sum} of your own money out of ${investment.name} to you?`);
    const toFloat = !putIn && toPlace && place === FLOAT;
    const text = (toFloat
      ? `The float goes up by ${sum} in today's M-Pesa shift, as a top-up. Do not record the top-up again on the M-Pesa page. Nothing is left in the till or drawer, and sales and profit stay as they are.`
      : business
      ? (putIn
        ? `It is the business's money, kept in the investment: ${least > 0 ? `${holding.map((p) => `the ${p.label.toLowerCase()} (${money(p.expected)})`).join(", ")} ${holding.length > 1 ? "are" : "is"} emptied` : "nothing was waiting in the drawer, till or bank"}, and the business's money, sales and profit stay as they are.`
          + (Number(values.amount) > least ? ` The other ${money(Number(values.amount) - least)} is your own money put into the business: it becomes the business's money too.` : "")
        : `It stays the business's money: the ${placeName(place)} goes up by ${sum}, kept there to be spent. It will not be counted as not invested yet, and the forms where you spend offer it first.`)
      : forMe ? "It leaves the business and becomes your own money. No drawer, till or bank changes, and it is not a cost, so profit stays as it is."
      : intoBusiness ? `It becomes your own money put into the business: the ${placeName(place)} goes up by ${sum}, ready to pay a cost. Sales and profit stay as they are.`
      : whose === CAPITAL ? "It becomes the business's money: no drawer, till or bank changes, and sales and profit stay as they are. To keep it yours, put it in your own account instead."
      : "It is not the business's money, so nothing in the business changes.")
      + (charged ? ` ${speed === "PHONE" ? "Standard, to the phone" : "Instant"}: the ${money(charge)} charge also leaves ${investment.name}, ${business || forMe ? "a cost of the business" : "from your own money"}, so it goes down by ${money(Number(values.amount) + Number(charge))}.`
        : !putIn ? " Standard, to the bank: no charge." : "");
    if (!(await confirmAction({ title, text, confirmButtonText: putIn ? "Record money added" : "Record money taken out" }))) return;
    setBusy(true);
    setError("");
    try {
      await api(`/api/v1/accounting/investments/${investment.id}/move/`, { method: "POST",
        body: JSON.stringify({ ...values, kind, source: whose, ...(toPlace ? { place } : {}), ...(putIn ? {} : { speed, charge: charged ? charge : null }),
          idempotency_key: crypto.randomUUID() }) });
      await onSaved();
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };
  return (
    <form className="loanRepay investForm" onSubmit={(event) => void submit(event)} aria-label={putIn ? "Add money" : "Take money out"}>
      <fieldset disabled={busy} className="loanFields">
        {!putIn ? <fieldset className="investWhose">
          <legend>Where does it go?</legend>
          {Number(investment.shop_value) > 0.004 && <>
            <p className="investHint">The business's money: <b>{money(investment.shop_value)}</b></p>
            <label><input type="radio" name="whose" checked={business && !float} onChange={() => choose(BUSINESS)} />
              To spend in the business<small>A cost, or stock to buy</small></label>
            {hasAgency && <label><input type="radio" name="whose" checked={business && float} onChange={() => choose(BUSINESS, true)} />
              Into the M-Pesa agency&apos;s float<small>A top-up in today&apos;s shift</small></label>}
            <label><input type="radio" name="whose" checked={forMe} onChange={() => choose(TAKEN)} />
              To me, for myself<small>It leaves the business</small></label>
          </>}
          {Number(investment.owner_value) > 0.004 && <>
            <p className="investHint">My own money: <b>{money(investment.owner_value)}</b></p>
            <label><input type="radio" name="whose" checked={whose === OWNER} onChange={() => choose(OWNER)} />
              To me<small>Nothing in the business changes</small></label>
            <label><input type="radio" name="whose" checked={intoBusiness && !float} onChange={() => choose(CAPITAL)} />
              Into the business, to spend<small>A cost, or stock to buy</small></label>
            {hasAgency && <label><input type="radio" name="whose" checked={intoBusiness && float} onChange={() => choose(CAPITAL, true)} />
              Into the M-Pesa agency&apos;s float<small>A top-up in today&apos;s shift</small></label>}
          </>}
        </fieldset> : ownAccount ? <p className="muted">Your own account: only your own money.</p> : <fieldset className="investWhose">
          <legend>Whose money</legend>
          <label><input type="radio" name="whose" checked={business} onChange={() => choose(BUSINESS)} /> The business's money
            {!putIn && <small>{money(investment.shop_value)}</small>}</label>
          {businessAccount && putIn
            ? <label><input type="radio" name="whose" checked={whose === CAPITAL} onChange={() => choose(CAPITAL)} /> My own money, put into the business</label>
            : (!businessAccount || ownIn) && <label><input type="radio" name="whose" checked={!business} onChange={() => choose(OWNER)} /> My own money
              {!putIn && <small>{money(investment.owner_value)}</small>}</label>}
        </fieldset>}
        {!putIn && <fieldset className="investWhose">
          <legend>How</legend>
          <label><input type="radio" name="speed" value="STANDARD" checked={speed === "STANDARD"} onChange={() => how("STANDARD")} required /> Standard, to the bank<small>free</small></label>
          <label><input type="radio" name="speed" value="PHONE" checked={speed === "PHONE"} onChange={() => how("PHONE")} /> Standard, to the phone<small>{money(WITHDRAWAL_CHARGE.PHONE)} charge</small></label>
          <label><input type="radio" name="speed" value="INSTANT" checked={speed === "INSTANT"} onChange={() => how("INSTANT")} /> Instant<small>{money(WITHDRAWAL_CHARGE.INSTANT)} charge</small></label>
        </fieldset>}
        {toPlace && place !== FLOAT && <FormField label={putIn ? "From" : "Kept until spent in"}>
          <select value={place} onChange={(event) => setPlace(event.target.value)}>
            {PLACES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </FormField>}
        {toPlace && place !== FLOAT && parts.length > 1 && <FormField label="Part">
          <select name="unit" value={part} onChange={(event) => setPart(event.target.value)}>{parts.map((part) => <option key={part.key} value={part.key}>{part.name}</option>)}</select>
        </FormField>}
        <FormField label={`Amount (${businessCurrency()})`} name="amount" type="number" min={least > 0 ? String(least) : "0.01"} step="0.01"
          max={putIn ? undefined : Math.max(Number(holds) || 0, 0)} value={amount} onChange={(event) => setAmount(event.target.value)} required />
        {charged && <FormField label={`Charge (${businessCurrency()})`} name="charge" type="number" min="0" step="0.01" value={charge}
          onChange={(event) => setCharge(event.target.value)} required />}
        <FormField label="Date" name="occurred_on" type="date" max={today()} defaultValue={today()} required />
        <FormField label="Reference" name="reference" maxLength={120} autoComplete="off" placeholder="Optional" />
        <FormField label={!putIn && (business || forMe) ? "What is it for?" : "Note"} name="note" maxLength={500} autoComplete="off"
          required={!putIn && (business || forMe)} minLength={!putIn && (business || forMe) ? 4 : undefined}
          placeholder={!putIn && (business || forMe) ? "e.g. Stock from Lycom, or school fees" : "Optional"} />
        {business && putIn && <p className="investHint">{least > 0
          ? <>Not invested yet: {money(least)} ({holding.map((p) => `${p.label.toLowerCase()} ${money(p.expected)}`).join(", ")}). At least this goes in.</>
          : "Nothing is waiting in the drawer, till or bank."}
          {Number(amount) > least + 0.004 && <> <b>{money(Number(amount) - Math.max(least, 0))}</b> of it is your own money put into the business.</>}</p>}
      </fieldset>
      <div className="actionRow">
        <button disabled={busy}>{putIn ? "Record money added" : "Record money taken out"}</button>
        <button type="button" className="secondary" onClick={onCancel}>Cancel</button>
      </div>
      <FormError title="Could not record it." message={error} />
    </form>
  );
}

// What the app expects the investment held at the end of a day: everything recorded on or before it, not undone.
export const valueOn = (investment, day) => (investment.movements || [])
  .filter((m) => !m.reversed_at && String(m.occurred_on).slice(0, 10) <= day)
  .reduce((sum, m) => sum + (m.kind === "DEPOSIT" || m.kind === "INTEREST" ? 1 : -1) * Number(m.amount), 0);
const monthEnd = (month) => {
  const [y, m] = month.split("-").map(Number);
  const last = new Date(Date.UTC(y, m, 0)).toISOString().slice(0, 10);
  return last < today() ? last : today();
};
const thisMonth = () => today().slice(0, 7);
const monthName = (month) => new Date(`${month}-15T12:00:00`).toLocaleDateString(undefined, { month: "long", year: "numeric" });

// A statement, given either way: the balance it shows on its date (compared with what the app expects that day, so
// money put in or taken out after the date does not count), or the interest it says was earned for a month.
function StatementForm({ investment, onSaved, onCancel }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [mode, setMode] = useState("BALANCE");
  const [day, setDay] = useState(today());
  const [month, setMonth] = useState(thisMonth());
  const expected = valueOn(investment, mode === "BALANCE" ? day : monthEnd(month));
  const later = mode === "BALANCE" && Math.abs(expected - Number(investment.value)) > 0.004;
  const submit = async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    const body = mode === "BALANCE" ? { balance: values.balance, occurred_on: day }
      : { interest: values.interest, occurred_on: monthEnd(month) };
    const difference = mode === "BALANCE" ? Number(values.balance) - expected : Number(values.interest);
    if (!(await confirmAction({ title: mode === "BALANCE" ? `Statement shows ${money(values.balance)} on ${date(day)}?` : `${monthName(month)}: interest ${money(values.interest)}?`,
      text: difference > 0 ? `${money(difference)} will be recorded as interest earned${mode === "BALANCE" ? "" : ` on ${date(monthEnd(month))}`} and added to the business's profit.`
        : difference < 0 ? `${money(-difference)} will be recorded as fees or a loss and taken off the business's profit.` : "This matches the app; nothing will be recorded.",
      confirmButtonText: "Record statement" }))) return;
    setBusy(true);
    setError("");
    try {
      await api(`/api/v1/accounting/investments/${investment.id}/statement/`, { method: "POST",
        body: JSON.stringify({ ...body, note: values.note || "", idempotency_key: crypto.randomUUID() }) });
      await onSaved();
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };
  return (
    <form className="loanRepay investForm" onSubmit={(event) => void submit(event)} aria-label="Record statement balance">
      <fieldset disabled={busy} className="loanFields">
        <fieldset className="investWhose">
          <legend>Record</legend>
          <label><input type="radio" name="mode" checked={mode === "BALANCE"} onChange={() => setMode("BALANCE")} /> Balance</label>
          <label><input type="radio" name="mode" checked={mode === "INTEREST"} onChange={() => setMode("INTEREST")} /> Interest for a month</label>
        </fieldset>
        {mode === "BALANCE" ? <>
          <FormField key="balance" label={`Balance (${businessCurrency()})`} name="balance" type="number" min="0" step="0.01" required />
          <FormField label="Statement date" name="occurred_on" type="date" max={today()} value={day}
            onChange={(event) => setDay(event.target.value || today())} required />
        </> : <>
          <FormField key="interest" label={`Interest after tax (${businessCurrency()})`} name="interest" type="number" step="0.01" required />
          <FormField label="Month" name="month" type="month" max={thisMonth()} value={month}
            onChange={(event) => setMonth(event.target.value || thisMonth())} required />
        </>}
        <FormField label="Note" name="note" maxLength={500} autoComplete="off" placeholder="Optional" />
        <p className="investHint">{mode === "BALANCE" ? <>Expected on {date(day)}: <b>{money(expected)}</b>. The difference is interest.
          {later && ` Moves after ${date(day)} are left out.`}</> : <>Expected at {date(monthEnd(month))}: <b>{money(expected)}</b> plus this interest. Fees: enter below zero.</>}</p>
      </fieldset>
      <div className="actionRow">
        <button disabled={busy}>Record statement</button>
        <button type="button" className="secondary" onClick={onCancel}>Cancel</button>
      </div>
      <FormError title="Could not record the statement." message={error} />
    </form>
  );
}

// Once a month: the rate the fund quotes now and, if to hand, the balance on its statement or app.
function MonthlyCheckForm({ investment, month, onSaved, onCancel }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const estimate = investment.estimate;
  const submit = async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    const difference = values.balance === "" ? 0 : Number(values.balance) - Number(investment.value);
    if (!(await confirmAction({ title: `${investment.name}: ${percent(values.annual_rate)} a year for ${month}?`,
      text: values.balance === "" ? "Only the rate is recorded. Add the balance when you have the statement to record the interest."
        : difference > 0 ? `The balance is ${money(values.balance)}, so ${money(difference)} is recorded as interest earned.`
          : difference < 0 ? `The balance is ${money(values.balance)}, so ${money(-difference)} is recorded as fees or a loss.`
            : "The balance agrees with the app; only the rate is recorded.",
      confirmButtonText: "Record monthly check" }))) return;
    setBusy(true);
    setError("");
    try {
      await api(`/api/v1/accounting/investments/${investment.id}/monthly/`, { method: "POST",
        body: JSON.stringify({ annual_rate: values.annual_rate, balance: values.balance === "" ? null : values.balance, note: values.note, idempotency_key: crypto.randomUUID() }) });
      await onSaved();
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };
  return (
    <form className="loanRepay investForm" onSubmit={(event) => void submit(event)} aria-label="Monthly check">
      <h4 className="investFormTitle">Monthly check · {month}</h4>
      <fieldset disabled={busy} className="loanFields">
        <FormField label="Yearly rate (%)" name="annual_rate" type="number" min="0" max="100" step="0.001" required
          defaultValue={investment.current_rate ? Number(investment.current_rate.annual_rate) : undefined} placeholder="e.g. 13.25" />
        <FormField label={`Balance today (${businessCurrency()})`} name="balance" type="number" min="0" step="0.01"
          placeholder={estimate ? `Optional · about ${Number(estimate.value).toLocaleString()}` : "Optional"} />
        <FormField label="Note" name="note" maxLength={500} autoComplete="off" placeholder="Optional" />
        <p className="investHint">The annual yield from the fund's app or SMS.{estimate ? ` Expected balance about ${money(estimate.value)}.` : ""}</p>
      </fieldset>
      <div className="actionRow">
        <button disabled={busy}>Record monthly check</button>
        <button type="button" className="secondary" onClick={onCancel}>Cancel</button>
      </div>
      <FormError title="Could not record the monthly check." message={error} />
    </form>
  );
}

// What the money earns now at today's rate, after withholding tax.
function Earning({ investment }) {
  const e = investment.earning;
  if (!e) return null;
  const tile = (label, period) => (
    <div><dt>{label}</dt><dd><strong>{money(e[period].net)}</strong>
      <small>{money(e[period].gross)} before tax</small></dd></div>
  );
  return (
    <section className="investEarning" aria-label={`What ${investment.name} earns`}>
      <p>At {percent(e.annual_rate)} a year it earns, after tax:</p>
      <dl className="investEarningTiles">
        {tile("A day", "day")}
        {tile("A month", "month")}
        {tile("A year", "year")}
      </dl>
      <p className="muted">A guide: the rate changes, and added interest earns interest too.</p>
    </section>
  );
}

// Every day from the first money put in, newest first: what is invested, what the day's interest added and the total after it.
function DayByDay({ investment }) {
  const days = investment.daily || [];
  if (!days.length) return null;
  const moved = (d) => Number(d.moved) > 0 ? <small> · + {money(d.moved)} put in</small>
    : Number(d.moved) < 0 ? <small> · − {money(-d.moved)} taken out</small> : null;
  return (
    <details className="investDaily">
      <summary>Day by day since {date(days[days.length - 1].date)}: {money(days[0].invested)} invested, worth {money(days[0].value)} today</summary>
      <table className="loanRepayments stackTable" aria-label={`${investment.name} day by day`}>
                <thead><tr><th>Date</th><th>Invested</th><th>Interest that day</th><th>Interest so far</th><th>Total</th></tr></thead>
        <tbody>{days.map((d) => (
          <tr key={d.date}>
            <td data-label="Date">{date(d.date)}</td>
            <td data-label="Invested">{money(d.invested)}{moved(d)}</td>
            <td data-label="Interest that day">{Number(d.interest) < 0 ? `− ${money(-d.interest)}` : `+ ${money(d.interest)}`}{d.statement && <small> · from statement</small>}</td>
            <td data-label="Interest so far">{money(d.interest_so_far)}</td>
            <td data-label="Total"><strong>{money(d.value)}</strong></td>
          </tr>))}</tbody>
      </table>
      <p className="muted">Interest is worked out each day on what is in the fund that day, at the fund's rate for that day, and added
        at each month end after {percent(investment.tax_rate)} tax. It is an estimate until a statement confirms it.</p>
    </details>
  );
}

// Where the rate comes from: the fund's published rate, kept up to date by the app, or typed in each month.
// Each statement next to what the app predicted for the same date, so the estimate can be checked month by month.
function StatementChecks({ investment }) {
  const rows = investment.statements || [];
  if (!rows.length) return null;
  const signed = (value) => (Number(value) < 0 ? `− ${money(-value)}` : `+ ${money(value)}`);
  return (
    <details className="investRates" open>
      <summary>Predicted and actual interest ({rows.length})</summary>
      <table className="loanRepayments stackTable">
        <caption>What the app predicted, next to what the statement showed</caption>
        <thead><tr><th scope="col">Statement</th><th scope="col">App predicted</th><th scope="col">Statement showed</th><th scope="col">Difference</th></tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={r.id}>
            <th scope="row" data-label="Statement">{date(r.date)}{r.since && <small className="muted"> · since {date(r.since)}</small>}</th>
            <td data-label="App predicted">{r.predicted == null ? "Not predicted" : signed(r.predicted)}</td>
            <td data-label="Statement showed">{signed(r.actual)}<small className="muted"> · balance {money(r.statement_balance)}</small></td>
            <td data-label="Difference">{r.difference == null ? "—" : Math.abs(Number(r.difference)) < 0.5 ? "Same" : signed(r.difference)}</td>
          </tr>))}</tbody>
      </table>
      <p className="muted">After {percent(investment.tax_rate)} tax. A big difference usually means a rate, date or amount differs from the statement.</p>
    </details>
  );
}

function RateSource({ investment, funds, canMove, onChanged }) {
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const fund = investment.fund;
  const follow = async (code) => {
    const name = funds.find((f) => f.code === code)?.name;
    if (!(await confirmAction({ title: code ? `Follow ${name}'s published rate?` : "Enter the rate yourself?",
      text: code ? "The app reads the rate on the fund's website every day. Each day's interest is worked out at that day's rate."
        : "The app stops updating the rate; record it with the monthly check.",
      confirmButtonText: code ? "Follow the fund's rate" : "Enter it myself" }))) return;
    setBusy(true);
    try {
      await api(`/api/v1/accounting/investments/${investment.id}/fund/`, { method: "POST", body: JSON.stringify({ fund: code }) });
      await onChanged();
    } catch (err) {
      setNote(err.message);
    } finally {
      setBusy(false);
    }
  };
  const checkNow = async () => {
    setBusy(true);
    setNote("");
    try {
      const result = await api(`/api/v1/accounting/investments/funds/${fund.code}/check/`, { method: "POST" });
      if (!result.started) {
        await onChanged();
        return;
      }
      // The check takes a minute or two; the page picks the rate up then.
      setNote(`Checking ${fund.short}'s current rate. It shows here in a minute or two.`);
      [90, 180].forEach((seconds) => setTimeout(() => void onChanged(), seconds * 1000));
    } catch (err) {
      setNote(err.message);
    } finally {
      setBusy(false);
    }
  };
  const suggested = !fund && guessFund(investment.name, funds);
  return (
    <div className="investSource">
      {fund
        ? <p>{fund.annual_rate != null
          ? <>Rate: <strong>{fund.short}'s published rate</strong>, {percent(fund.annual_rate)} a year
            {fund.effective_annual_rate != null && <> ({percent(fund.effective_annual_rate)} with monthly interest added)</>}, as of {date(fund.as_of)}.
            {" "}Checked {date(fund.checked_on)}; next check by {date(fund.next_check_on)}.</>
          : <>Rate: follows <strong>{fund.name}</strong>. The app is getting its current rate.</>}</p>
        : <p>Rate: entered by hand with the monthly check.</p>}
      {canMove && <div className="actionRow">
        {fund?.can_check_now && <button type="button" className="secondary" disabled={busy} onClick={() => void checkNow()}>
          {busy ? "Checking…" : `Check ${fund.short}'s rate now`}</button>}
        {fund
          ? <button type="button" className="linkButton" disabled={busy} onClick={() => void follow("")}>Enter the rate myself instead</button>
          : funds.map((f) => <button key={f.code} type="button" className={f.code === suggested ? "secondary" : "linkButton"} disabled={busy}
            onClick={() => void follow(f.code)}>Follow {f.name}'s published rate</button>)}
      </div>}
      {note && <p className="muted" role="status">{note}</p>}
    </div>
  );
}

// Everything sold and not invested yet, in two parts (2026-12-29, owner: "the profit goes to personal account and other
// cost of sale is what goes to the business account"): the cost of the goods into the business's account and the profit
// into the owner's own. With no own account, all of it goes into the business's.
function InvestSoldForm({ split, commission = [], investments, toSpend = 0, onSaved, onCancel }) {
  const businessFunds = investments.filter((i) => !isOwn(i));
  const ownFunds = investments.filter(isOwn);
  const two = ownFunds.length > 0;
  const sold = Math.max(Number(split?.held || 0), 0);
  const kept = commission.reduce((sum, row) => sum + Number(row.amount || 0), 0);
  const [day, setDay] = useState(today());
  const withCommission = kept > 0.004 && day === today();
  const held = Math.round((sold + (withCommission ? kept : 0)) * 100) / 100;
  // Commission is profit. What was really sent to each account: all of its part unless the owner types another amount.
  const profit = two ? Math.round((Math.max(Number(split?.profit || 0), 0) + (withCommission ? kept : 0)) * 100) / 100 : 0;
  const cost = Math.round((held - profit) * 100) / 100;
  const [typed, setTyped] = useState(null);
  const sent = typed ?? String(cost);
  const [typedProfit, setTypedProfit] = useState(null);
  const mine = two ? typedProfit ?? String(profit) : "0";
  const rest = Math.max(Math.round((held - Number(sent || 0) - Number(mine || 0)) * 100) / 100, 0);
  const over = Math.max(Math.round((Number(sent || 0) + Number(mine || 0) - held) * 100) / 100, 0);
  const back = Math.min(over, toSpend);  // money taken out and not spent goes back in before any of your own
  const extra = Math.round((over - back) * 100) / 100;
  const [side, setSide] = useState("CASH");
  const [business, setBusiness] = useState(businessFunds[0] ? String(businessFunds[0].id) : "");
  const [own, setOwn] = useState(ownFunds[0] ? String(ownFunds[0].id) : "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const name = businessFunds.find((i) => String(i.id) === business)?.name;
  const ownName = ownFunds.find((i) => String(i.id) === own)?.name;
  const submit = async (event) => {
    event.preventDefault();
    if (!(await confirmAction({ title: two ? `${money(sent)} to ${name}, ${money(mine)} to ${ownName}?` : `Invest ${money(sent)} in ${name}?`,
      text: (rest > 0 ? `The other ${money(rest)} was not sent: it stays in the drawer, till or bank, not invested yet` : "All that was sold goes in")
        + (back > 0 ? `, with ${money(back)} taken out before and not spent` : "") + (extra > 0 ? `, and ${money(extra)} is your own money put into the business` : "") + (withCommission ? `, and the ${money(kept)} commission comes out of the M-Pesa agency `
        + (side === "CASH" ? "as cash from its drawer" : "from its float") : "") + (two
        ? `. The cost of the goods stays the business's money. The profit becomes your own money: send each amount to its account in the fund's app.`
        : ". All of it stays the business's money, the cost of goods and the profit."),
      confirmButtonText: "Invest it" }))) return;
    setBusy(true);
    setError("");
    try {
      await api("/api/v1/accounting/investments/sold/", { method: "POST", body: JSON.stringify({ business_fund: Number(business),
        occurred_on: day, commission_from: side, ...(two ? { own_fund: Number(own), amount: sent || "0", profit: mine || "0" }
          : rest > 0 || over > 0 ? { amount: sent } : {}), idempotency_key: crypto.randomUUID() }) });
      await onSaved();
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };
  if (!businessFunds.length) return <section className="formCard investForm" aria-label="Invest what was sold">
    <h2>Invest what was sold</h2>
    <p>Add the business's account first: what was sold goes there.</p>
    <div className="actionRow"><button type="button" className="secondary" onClick={onCancel}>Close</button></div>
  </section>;
  return (
    <form className="formCard investForm" onSubmit={(event) => void submit(event)} aria-label="Invest what was sold">
      <h2>Invest what was sold</h2>
      <p className="muted">{money(held)} was sold and is not invested yet. {two
        ? "The cost of the goods goes into the business's account and the profit into your own."
        : "It goes into the business's account. Add your own account to send the profit there."}</p>
      <dl className="investSoldParts">
        {sold > 0.004 && <>
          <div><dt>Cost of goods<small>Buys the stock again</small></dt><dd>{money(split.cost)}</dd></div>
          <div><dt>Profit<small>{Number(split.running_costs) > 0.004 ? `After ${money(split.running_costs)} running costs paid from it` : two ? "Goes to your own account" : "Stays the business's: you have no own account yet"}</small></dt>
            <dd>{money(split.profit)}</dd></div>
        </>}
        {kept > 0.004 && <div><dt>M-Pesa commission<small>{withCommission
          ? `In ${commission.map((row) => row.label).join(" and ")}: comes out of the agency today`
          : "Stays in the agency: commission is invested on today's date only"}</small></dt><dd>{money(kept)}</dd></div>}
      </dl>
      <fieldset disabled={busy} className="loanFields">
        <FormField label="The business's account">
          <select value={business} onChange={(event) => setBusiness(event.target.value)}>
            {businessFunds.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}</select>
        </FormField>
        <FormField label={two ? `Cost of goods sent (${businessCurrency()})` : `Amount sent (${businessCurrency()})`} type="number"
          min={two ? "0" : "0.01"} step="0.01" value={sent} onChange={(event) => setTyped(event.target.value)} required />
        {two && <>
          <FormField label="Your own account">
            <select value={own} onChange={(event) => setOwn(event.target.value)}>
              {ownFunds.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}</select>
          </FormField>
          <FormField label={`Profit sent (${businessCurrency()})`} type="number" min="0" max={profit} step="0.01" value={mine}
            onChange={(event) => setTypedProfit(event.target.value)} required />
        </>}
        {rest > 0 && <label className="checkRow"><input type="checkbox" required /> The other {money(rest)} was not sent: it is still in the drawer, till or bank</label>}
        {back > 0 && <p className="investHint">{money(back)} of it is money taken out before and not spent, going back in.</p>}
        {extra > 0 && <p className="investHint">{money(extra)} of it is your own money put into the business.</p>}
        <FormField label="Date the money went in" name="occurred_on" type="date" max={today()} value={day} onChange={(event) => setDay(event.target.value)} required />
        {withCommission && <FormField label="The commission leaves the agency">
          <select value={side} onChange={(event) => setSide(event.target.value)}>
            <option value="CASH">As cash from the agency's drawer</option>
            <option value="FLOAT">Sent from the float</option>
          </select>
        </FormField>}
      </fieldset>
      <div className="actionRow">
        <button disabled={busy}>Invest it</button>
        <button type="button" className="secondary" onClick={onCancel}>Cancel</button>
      </div>
      <FormError title="Could not invest it." message={error} />
    </form>
  );
}

// Money moved from this account to another. It becomes whose the other account is (2026-11-29, owner: "business money
// can be moved to personal or vise versa"): the business's money into your own account is you taking it out of the
// business; your own into the business's account is you putting it into the business. Moving all the business's
// money out can make this one your own account in the same step.
function TransferForm({ investment, others, canRename, onSaved, onCancel }) {
  const business = Number(investment.shop_value) > 0.004;
  const [whose, setWhose] = useState(business ? BUSINESS : OWNER);
  const targets = others;
  const [to, setTo] = useState(targets[0] ? String(targets[0].id) : "");
  const holds = Math.max(Number(whose === BUSINESS ? investment.shop_value : investment.owner_value) || 0, 0);
  const [amount, setAmount] = useState(String(holds));
  const [makeOwn, setMakeOwn] = useState(canRename && whose === BUSINESS && !isOwn(investment));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const all = whose === BUSINESS && Math.abs(Number(amount) - holds) < 0.005;
  const choose = (next) => {
    setWhose(next);
    if (!others.some((i) => String(i.id) === to)) setTo(others[0] ? String(others[0].id) : "");
    setAmount(String(Math.max(Number(next === BUSINESS ? investment.shop_value : investment.owner_value) || 0, 0)));
  };
  const target = others.find((i) => String(i.id) === to);
  const submit = async (event) => {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    const day = values.get("occurred_on");
    const note = values.get("note") || "";
    const own = makeOwn && all;
    if (!(await confirmAction({ title: `Move ${money(amount)} of ${whose === BUSINESS ? "the business's" : "your own"} money from ${investment.name} to ${target?.name}?`,
      text: (whose === BUSINESS && isOwn(target) ? `You are taking it out of the business: the business's money goes down by ${money(amount)} and it becomes your own money. Sales and profit stay as they are.`
        : whose === OWNER && target && !isOwn(target) ? `You are putting it into the business: it becomes the business's money, and sales and profit stay as they are.`
        : `It stays ${whose === BUSINESS ? "the business's money: its money, sales and profit do not change" : "your own money, out of the business's books"}.`)
        + (own ? ` ${investment.name} then becomes your own account: the interest it earns from now on is yours.` : ""),
      confirmButtonText: "Move it" }))) return;
    setBusy(true);
    setError("");
    try {
      await api(`/api/v1/accounting/investments/${investment.id}/transfer/`, { method: "POST", body: JSON.stringify({
        to: Number(to), amount, whose, occurred_on: day, note, make_own: own, idempotency_key: crypto.randomUUID() }) });
      await onSaved();
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };
  return (
    <form className="loanRepay investForm" onSubmit={(event) => void submit(event)} aria-label="Move to another account">
      <fieldset disabled={busy} className="loanFields">
        <fieldset className="investWhose">
          <legend>Whose money</legend>
          <label><input type="radio" name="transfer-whose" checked={whose === BUSINESS} disabled={!business} onChange={() => choose(BUSINESS)} /> The business's
            <small>{money(investment.shop_value)}</small></label>
          <label><input type="radio" name="transfer-whose" checked={whose === OWNER} onChange={() => choose(OWNER)} /> My own
            <small>{money(investment.owner_value)}</small></label>
        </fieldset>
        <FormField label="To">
          <select value={to} onChange={(event) => setTo(event.target.value)} required>
            {targets.map((i) => <option key={i.id} value={i.id}>{i.name}{isOwn(i) ? " (your own)" : " (business)"}</option>)}
          </select>
        </FormField>
        <FormField label={`Amount (${businessCurrency()})`} type="number" min="0.01" max={String(holds)} step="0.01" value={amount}
          onChange={(event) => setAmount(event.target.value)} required />
        <FormField label="Date" name="occurred_on" type="date" max={today()} defaultValue={today()} required />
        {whose === BUSINESS && target && isOwn(target) && <FormField label="What is it for?" name="note" maxLength={500} autoComplete="off"
          required={!(makeOwn && all)} minLength={4} placeholder="e.g. Profit for November, or school fees" />}
        {canRename && whose === BUSINESS && !isOwn(investment) && <label className="checkRow">
          <input type="checkbox" checked={makeOwn && all} disabled={!all} onChange={(event) => setMakeOwn(event.target.checked)} />
          Then make this my own account</label>}
        {target && (whose === BUSINESS) === isOwn(target) && <p className="investHint">{whose === BUSINESS
          ? "It becomes your own money, out of the business." : "It becomes the business's money."}</p>}
      </fieldset>
      {!targets.length && <p className="investWarning">Add the other account first.</p>}
      <div className="actionRow">
        <button disabled={busy || !targets.length}>Move it</button>
        <button type="button" className="secondary" onClick={onCancel}>Cancel</button>
      </div>
      <FormError title="Could not move it." message={error} />
    </form>
  );
}

function InvestmentCard({ investment, others = [], funds, places = [], preset, month, canMove, canCorrect, canRemove, canRename, onChanged, moneySplit }) {
  const [form, setForm] = useState(null);
  // Entries undone by mistake stay on record but are folded away, so the history reads like the fund's statement.
  const [showUndone, setShowUndone] = useState(false);
  const undoneCount = investment.movements.filter((m) => m.reversed_at).length;
  // Money already in the fund marked as the business's is kept as a pair (in as the business's, out as yours) that does
  // not change the total: it shows as one line, so the history lists only what really went in or out of the fund.
  const history = (showUndone ? investment.movements : investment.movements.filter((m) => !m.reversed_at)).filter((m) => m.switch !== "own");
  // Only the latest few entries, so the card stays short; the rest open with one click.
  const [showAll, setShowAll] = useState(false);
  const RECENT = 5;
  const allPages = usePages(history, { reset: showUndone });
  const shown = showAll ? allPages.rows : history.slice(0, RECENT);
  const [error, setError] = useState("");
  const card = useRef(null);
  useEffect(() => {
    if (!preset) return;
    setForm(preset.kind || "MONTHLY");
    card.current?.scrollIntoView?.({ behavior: "smooth", block: "start" });
  }, [preset]);
  const done = async () => { setForm(null); await onChanged(); };
  const rate = investment.current_rate;
  const published = investment.fund?.annual_rate != null ? investment.fund : null;
  // An account following a fund's current rate needs no monthly rate check; its balance is still updated from statements.
  const automatic = Boolean(investment.fund?.fresh);
  // An account recorded by mistake: everything in it is undone, so each amount goes back where it came from.
  const removeAll = async () => {
    const values = await askForm({ title: `Remove ${investment.name}?`,
      text: Number(investment.value) > 0 || investment.movements.some((m) => !m.reversed_at)
        ? `Everything recorded in it is undone: ${money(investment.value)} goes back where it came from and it no longer shows here.`
        : "It no longer shows here.",
      confirmButtonText: "Remove", fields: [{ name: "reason", label: "Reason", required: true, placeholder: "e.g. added by mistake" }] });
    if (!values) return;
    setError("");
    try {
      await api(`/api/v1/accounting/investments/${investment.id}/remove/`, { method: "POST", body: JSON.stringify({ reason: values.reason }) });
      await onChanged();
    } catch (err) {
      setError(err.message);
    }
  };
  // Whose account it is. It becomes your own only while it holds none of the business's money (the server says so).
  const switchHolder = async () => {
    const own = !isOwn(investment);
    if (!(await confirmAction({ title: own ? `Make ${investment.name} your own account?` : `Make ${investment.name} the business's account?`,
      text: own ? "Only your own money goes into it: what you move there from the business's account, or put in yourself. The interest it earns from now on is yours, not the business's profit."
        : "Everything sold can then go into it, cost of goods and profit, and the interest it earns from now on is the business's profit.",
      confirmButtonText: own ? "Make it my own" : "Make it the business's" }))) return;
    setError("");
    try {
      await api(`/api/v1/accounting/investments/${investment.id}/holder/`, { method: "POST", body: JSON.stringify({ holder: own ? OWN_ACCOUNT : BUSINESS_ACCOUNT }) });
      await onChanged();
    } catch (err) {
      setError(err.message);
    }
  };
  // Money first recorded as your own that was really the business's: from which place, and how much of it.
  const markBusiness = async (m) => {
    const values = await askForm({ title: `Was this ${money(m.amount)} the business's money?`,
      text: `It came out of the business's place on ${date(m.occurred_on)}: that place goes down by it and the business's money in ${investment.name} goes up. Sales and profit stay as they are.`,
      confirmButtonText: "It was the business's money", fields: [
        { name: "place", label: "It came from", type: "select", value: places[0]?.key ?? "MPESA",
          options: places.length ? places.map((p) => [p.key, `${p.label} (expects ${money(p.expected)})`]) : PLACES },
        { name: "amount", label: `How much of it was the business's (${businessCurrency()})`, type: "number", value: String(Number(m.amount)), max: String(Number(m.amount)), required: true },
      ] });
    if (!values) return;
    setError("");
    try {
      await api(`/api/v1/accounting/investments/movements/${m.id}/business/`, { method: "POST", body: JSON.stringify(values) });
      await onChanged();
    } catch (err) {
      setError(err.message);
    }
  };
  const undo = async (m) => {
    const values = await askForm({ title: `Undo this ${KIND[m.kind].toLowerCase()} of ${money(m.amount)}?`,
      text: `The investment's value goes back to what it was${m.kind === "INTEREST" || m.kind === "FEE" ? ", and the business's profit with it" : ""}. If it topped up the M-Pesa float, that top-up is undone too.`,
      confirmButtonText: "Undo", fields: [{ name: "reason", label: "Reason", required: true, placeholder: "e.g. entered twice" }] });
    if (!values) return;
    setError("");
    try {
      await api(`/api/v1/accounting/investments/movements/${m.id}/undo/`, { method: "POST", body: JSON.stringify({ reason: values.reason }) });
      await onChanged();
    } catch (err) {
      setError(err.message);
    }
  };
  return (
    <li className={`loanCard${investment.check_due ? " investDue" : ""}`} ref={card}>
      <header className="loanCardHead">
        <div>
          <h3>{investment.name}</h3>
          <span className={`investHolder${isOwn(investment) ? " own" : ""}`}>{isOwn(investment) ? "Your own account" : "Business account"}</span>
          {investment.account_number && <p className="muted">Account {investment.account_number}</p>}
        </div>
        {published
          ? <span className="loanStatus investRate" title={`As of ${date(published.as_of)}, checked ${date(published.checked_on)}`}>
            {percent(published.annual_rate)} a year · {published.short} rate, automatic</span>
          : rate
            ? <span className="loanStatus investRate" title={`Recorded ${date(rate.recorded_on)}`}>{percent(rate.annual_rate)} a year · {rate.label}</span>
            : <span className="loanStatus overdue">No rate recorded</span>}
      </header>
      <Risk kind={investment.kind} />
      <dl className="loanFigures">
        <div className="loanFigureWide"><dt>Total invested</dt><dd><strong>{money(investment.value)}</strong> <small>with interest</small>
          {investment.fund_check && <> <FundCheckLine check={investment.fund_check} short={investment.fund?.short || "the fund"} /></>}</dd></div>
        {Number(investment.value) > 0 && (isOwn(investment) || Number(investment.owner_value) > 0.004) && <div className="loanFigureWide"><dt>Whose it is</dt>
          <dd>Business {money(investment.shop_value)} · Your own {money(investment.owner_value)}</dd></div>}
        {moneySplit && <div className="loanFigureWide"><dt>Of the business's money</dt>
          <dd>Cost of goods sold {money(moneySplit.cost)} <small>buys the stock again</small> · Profit {money(moneySplit.profit)}
            {Number(moneySplit.interest) ? <small> with {money(moneySplit.interest)} interest</small> : null}</dd></div>}
        <div><dt>Put in</dt><dd>{money(investment.put_in)}</dd></div>
        <div><dt>Taken out</dt><dd>{money(investment.taken_out)}</dd></div>
        <div><dt>Interest earned</dt><dd>{money(investment.interest)}{Number(investment.fees) ? <small> · fees {money(investment.fees)}</small> : null}</dd></div>
        {investment.estimate && <div><dt>Since the statement</dt>
          <dd>+ {money(investment.estimate.net)} <small>estimated, after tax</small></dd></div>}
        {investment.estimate && <div><dt>Worth today</dt><dd>{money(investment.estimate.value)}</dd></div>}
      </dl>
      <Earning investment={investment} />
      <DayByDay investment={investment} />
      <StatementChecks investment={investment} />
      <RateSource investment={investment} funds={funds} canMove={canMove} onChanged={onChanged} />
      {investment.check_due && <p className="investWarning">{month}'s check is due: record the rate {investment.name} pays now
        {canMove ? " with “Monthly check” below." : ". Ask someone who manages investments to do it."}</p>}
      {investment.notes && <p className="loanNote">{investment.notes}</p>}
      {history.length > 0 && (
        <table className="loanRepayments stackTable investHistory">
          <caption>History</caption>
          <thead><tr><th>Date</th><th>What</th><th>Amount</th><th>From / to</th><th>Reference</th><th><span className="visuallyHidden">Action</span></th></tr></thead>
          <tbody>{shown.map((m) => (
            <tr key={m.id} className={m.reversed_at ? "muted" : undefined}>
              <td data-label="Date">{date(m.occurred_on)}</td>
              <td data-label="What">{m.switch ? "Marked as the business's money" : m.charge_of ? (/^Phone/.test(m.note || "") ? "Charge for sending to the phone" : "Instant withdrawal charge")
                : m.transfer ? (m.kind === "DEPOSIT" ? "Moved in" : "Moved out") : KIND[m.kind]}
                {m.speed && <small> · {{ INSTANT: "instant", PHONE: "standard, to the phone" }[m.speed] || "standard, to the bank"}</small>}{m.statement_balance ? <small> · statement {money(m.statement_balance)}</small> : null}
                {m.purchase && <small className="investPurchase"> · paid for stock {m.purchase.receipt_number}{m.purchase.supplier && ` (${m.purchase.supplier})`}</small>}</td>
              <td data-label="Amount">{money(m.amount)}{m.switch && <small> · already in it</small>}
                {m.reversed_at && <small> · undone ({m.reverse_reason})</small>}</td>
              <td data-label="From / to">{m.transfer ? <>{m.whose === BUSINESS ? "Business" : "My own"}<small> · {m.note.split(":")[0].replace(/^Moved (to|from) /, "")}</small></>
                : m.whose === BUSINESS ? (m.kind === "DEPOSIT" || m.kind === "WITHDRAWAL" ? <>Business<small> · {m.source ? placeName(m.source) : "taken by me"}</small></> : "Business")
                : m.source === OWNER ? (m.kind === "DEPOSIT" ? "My own money" : "Me") : "—"}</td>
              <td data-label="Reference"><span className="investRef" title={m.reference || m.note || undefined}>{m.reference || m.note || "—"}</span></td>
              <td className="stackActions">{!m.reversed_at && canCorrect && <div className="actionRow">
                {m.kind === "DEPOSIT" && m.whose !== BUSINESS && !m.purchase && !m.transfer && <button type="button" className="secondary" onClick={() => void markBusiness(m)}>It was the business's money</button>}
                <button type="button" className="secondary" onClick={() => void undo(m)}>Undo</button></div>}</td>
            </tr>
          ))}</tbody>
        </table>
      )}
      {showAll && <Pager {...allPages} noun="entries" />}
      {(history.length > RECENT || undoneCount > 0) && <div className="actionRow">
        {history.length > RECENT && <button type="button" className="linkButton" onClick={() => setShowAll(!showAll)}>
          {showAll ? "Show only the latest" : `Show all history (${history.length})`}</button>}
        {undoneCount > 0 && <button type="button" className="linkButton" onClick={() => setShowUndone(!showUndone)}>
          {showUndone ? "Hide undone entries" : `Show undone entries (${undoneCount})`}</button>}
      </div>}
      {investment.rates.length > 0 && (
        <details className="investRates">
          <summary>Monthly rates ({investment.rates.length})</summary>
          <table className="loanRepayments stackTable">
            <thead><tr><th>Month</th><th>Yearly rate</th><th>Balance seen</th><th>Recorded</th></tr></thead>
            <tbody>{investment.rates.map((r) => (
              <tr key={r.month}><td data-label="Month">{r.label}</td><td data-label="Yearly rate">{percent(r.annual_rate)}{r.automatic && <small> · automatic</small>}</td><td data-label="Balance seen">{r.statement_balance != null ? money(r.statement_balance) : "—"}</td>
                <td data-label="Recorded">{date(r.recorded_on)}{r.recorded_by && ` · ${r.recorded_by}`}</td></tr>))}</tbody>
          </table>
        </details>
      )}
      {form === "MONTHLY" ? <MonthlyCheckForm investment={investment} month={month} onCancel={() => setForm(null)} onSaved={done} />
        : form === "STATEMENT"
          ? <StatementForm investment={investment} onCancel={() => setForm(null)} onSaved={done} />
        : form === "TRANSFER"
          ? <TransferForm investment={investment} others={others} canRename={canRename} onCancel={() => setForm(null)} onSaved={done} />
          : canMove && <div className="actionRow">
            {!automatic && <button type="button" className={investment.check_due ? undefined : "secondary"} onClick={() => setForm("MONTHLY")}>Monthly check</button>}
            {others.length > 0 && Number(investment.value) > 0 && <button type="button" onClick={() => setForm("TRANSFER")}>Switch to another account</button>}
            <button type="button" className="secondary" onClick={() => setForm("STATEMENT")}>Update from statement</button>
          </div>}
      {!form && (canRemove || canRename) && <div className="actionRow">
        {canRename && <button type="button" className="linkButton" onClick={() => void switchHolder()}>
          {isOwn(investment) ? "Make it the business's account" : "Make it my own account"}</button>}
        {canRemove && <button type="button" className="linkButton" onClick={() => void removeAll()}>Remove this investment</button>}
      </div>}
      <FormError title="Could not do it." message={error} />
    </li>
  );
}

// The business's money in its investments split into cost of goods sold and profit (business_split's in_investments),
// shared between the business's accounts by how much of its money each holds; interest goes with the profit.
const splitFor = (data) => (account) => {
  const all = data?.business_money_split?.in_investments;
  const held = Number(account.shop_value) || 0;
  if (!all || isOwn(account) || held <= 0.004) return null;
  const total = (data.investments || []).filter((i) => !isOwn(i)).reduce((sum, i) => sum + Math.max(Number(i.shop_value) || 0, 0), 0);
  const share = total > 0 ? held / total : 0;
  const profit = Math.round(Number(all.profit) * share * 100) / 100;
  return { cost: Math.round((held - profit) * 100) / 100, profit, interest: Math.round(Number(data.business_money_split.interest || 0) * share * 100) / 100 };
};

export function InvestmentsPage() {
  const { user } = useAuth();
  const can = (permission) => Boolean(user?.permissions?.includes(permission));
  const [data, setData] = useState();
  const accountSplit = splitFor(data);
  const [error, setError] = useState("");
  const [adding, setAdding] = useState(false); // true, or "deposit" when money goes in once it is added
  const [choosing, setChoosing] = useState(false); // true, or {start: account id} once a new account is added
  const [preset, setPreset] = useState(null);
  const [investing, setInvesting] = useState(false);
  // Sent here by a cost bigger than the money in hand (?take=amount&to=CASH&unit=SHOP&back=expenses): Take money out
  // opens with that amount going into that place; once it is recorded, a link leads back to record the cost.
  const [params, setParams] = useSearchParams();
  const asked = Number(params.get("take")) > 0
    ? { amount: Number(params.get("take")), place: params.get("to") || "CASH", unit: params.get("unit") || undefined, back: params.get("back") } : null;
  const [taking, setTaking] = useState(asked);
  const [taken, setTaken] = useState(null);
  const { taken: waitingToSpend, reload: loadToSpend } = useMoneyToSpend();
  const [checking, setChecking] = useState(null); // the code of the fund whose balances are being checked
  const load = async () => {
    try {
      const [page] = await Promise.all([api("/api/v1/accounting/investments/"), data ? loadToSpend() : null]);
      setData(page);
      setError("");
    } catch (err) {
      // A refresh that fails (coming back from the fund's app on a weak network, say) keeps the page and what is typed in it.
      if (!data) setError(err.message);
    }
  };
  useEffect(() => { void load(); }, []);
  useLiveRefresh(load);
  if (error) return <ErrorState message={error} retry={load} />;
  if (!data) return <Loading />;
  const canMove = can("accounting.add_investmentmovement");
  const due = data.investments.filter((i) => i.check_due);
  const rated = data.investments.find((i) => i.earning) || data.investments.find((i) => i.current_rate);
  const ratedAt = rated?.earning ? rated.earning.annual_rate : rated?.current_rate?.annual_rate;
  const ratedFrom = rated ? (rated.fund?.annual_rate != null ? `${rated.fund.short}'s published rate as of ${date(rated.fund.as_of)}` : `${rated.name}, ${rated.current_rate?.label}`) : "";
  const funds = data.funds || [];
  const earning = data.earning;
  const split = data.not_invested_split;
  // Money taken out to spend is in the same places, but it is not waiting to be invested: each place shows only what was sold.
  const toSpend = Number(data.to_spend || 0);
  const soldPlaces = (data.business_places || []).map((place) => ({ ...place, expected: place.sold ?? place.expected }));
  const commission = data.agency_commission || [];
  // Accounts that follow a fund, checked together against the fund's own app; those off, or not checked since money moved.
  const check = (code) => { setAdding(false); setChoosing(false); setInvesting(false); setTaking(false); setChecking(code); };
  const beingChecked = checking ? data.investments.filter((i) => i.fund?.code === checking) : [];
  const surprised = (code) => Boolean(data.fund_checks?.find((f) => f.code === code)?.surprise);
  const unchecked = data.investments.filter((i) => i.fund && i.fund_check && (Number(i.fund_check.gap) || i.fund_check.since > 0 || surprised(i.fund.code)))
    .map((i) => ({ name: i.name, surprise: surprised(i.fund.code), gap: i.fund_check.gap, fund: i.fund.short, code: i.fund.code }));
  // One check button for a fund, since a check takes every account's balance: in the reminder while it shows, else at the top.
  const toCheck = [...new Map(data.investments.filter((i) => i.fund).map((i) => [i.fund.code, i.fund.short]))].filter(([code]) => code !== unchecked[0]?.code);
  const toInvest = Number(split?.held) > 0.004 || commission.length > 0;
  return (
    <>
      <div className="loanSummary">
        <h1>Investments</h1>
        {!adding && !choosing && !investing && !taking && !checking && <div className="actionRow">
          {canMove && toInvest && <button type="button" onClick={() => setInvesting(true)}>Invest what was sold</button>}
          {canMove && <button type="button" className={toInvest ? "secondary" : undefined}
            onClick={() => (data.investments.length ? setChoosing(true) : setAdding("deposit"))}>Add money</button>}
          {canMove && data.investments.some((i) => Number(i.value) > 0.004) && <button type="button" className="secondary"
            onClick={() => { setTaken(null); setTaking(true); }}>Take money out</button>}
          {canMove && toCheck.map(([code, short]) => <button key={code} type="button" className="secondary" onClick={() => check(code)}>Check with {short}</button>)}
          {can("accounting.add_investment") && <button type="button" className="secondary" onClick={() => setAdding(true)}>Add investment account</button>}
        </div>}
      </div>
      <p className="muted">The business's account holds the business's money; your own account holds yours.</p>
      <div className="metrics investMetrics">
        <article><span>Total invested</span><strong>{money(data.total_value)}</strong>
          <small>{money(data.invested)} put in + {money(data.interest_earned)} interest</small></article>
        {data.worth_today != null && Number(data.worth_today) !== Number(data.total_value) &&
          <article><span>Worth today</span><strong>{money(data.worth_today)}</strong>
            <small>+ {money(data.estimated_interest)} interest since the statement</small></article>}
        {data.business_money_to_invest && <BusinessMoneyToInvest figures={data.business_money_to_invest} money={money} />}
        {Number(data.total_value) > 0 && <>
          <article><span>The business's money in investments</span><strong>{money(data.shop_value)}</strong>
            <small>From its parts, plus all interest; the lines are below</small>
            <MoneySplit split={data.business_money_split?.in_investments} interest={data.business_money_split?.interest} /></article>
          <article><span>Your own money</span><strong>{money(data.owner_value)}</strong>
            <small>Kept out of the business's books</small></article>
        </>}
        {data.business_in_places != null && <NotInvested total={Number(data.business_in_places) - toSpend}
          places={soldPlaces.map((place) => ({ label: place.label, amount: place.expected }))} split={split} money={money} />}
        {toSpend > 0.004 && <article aria-label="Taken out to spend"><span>Taken out to spend</span><strong>{money(toSpend)}</strong>
          {waitingToSpend.map((row) => <small key={row.id}>{takenWords(row)}</small>)}
          <small>Already out: not counted in the business's money. Goes down by itself as you <Link to="/admin/expenses">record what you spend</Link>.</small></article>}
      </div>
      {/* What the business is worth, in its own card: its stock, what the M-Pesa agency holds, its money and what it is owed. */}
      {data.business_worth && <div className="investWorth"><BusinessWorth worth={data.business_worth} money={money} /></div>}
      {Number(data.shop_value) > 0 && <BusinessSources total={data.shop_value} breakdown={data.business_breakdown}
        soFar={businessInterestSoFar(data.investments)} />}
      {due.length > 0 && <section className="investReminder" role="status" aria-label="Monthly check due">
        <div>
          <b>Monthly check due for {data.this_month}</b>
          <p>Record the rate {due.map((i) => i.name).join(" and ")} {due.length > 1 ? "pay" : "pays"} now, and the balance if you have the statement,
            so estimates and interest stay right.</p>
        </div>
        {canMove && <button type="button" onClick={() => setPreset({ id: due[0].id, kind: "MONTHLY", nonce: Date.now() })}>
          Do the check{due.length > 1 ? ` for ${due[0].name}` : ""}</button>}
      </section>}
      {beingChecked.length > 0 && canMove && <FundCheckForm key={checking} accounts={beingChecked} short={beingChecked[0].fund.short} surprise={surprised(checking)}
        onCancel={() => setChecking(null)} onDone={async () => { setChecking(null); await load(); }} />}
      {!checking && <FundCheckReminder rows={unchecked.filter((row) => row.code === unchecked[0].code)}
        action={canMove ? <button type="button" onClick={() => check(unchecked[0].code)}>Check with {unchecked[0]?.fund}</button> : <span />} />}
      {commission.length > 0 && !investing && <CommissionReminder rows={commission}
        action={canMove ? <button type="button" onClick={() => setInvesting(true)}>Invest it</button> : <span />} />}
      {investing && <InvestSoldForm key={data.investments.map((i) => `${i.id}${i.holder}`).join()} split={split} commission={commission} investments={data.investments} toSpend={toSpend}
        onCancel={() => setInvesting(false)} onSaved={async () => { setInvesting(false); await load(); }} />}
      {taken && <p className="investHint" role="status">{taken.text}{taken.back === "expenses" && <> <Link to="/admin/expenses">Back to expenses</Link> to record the cost.</>}</p>}
      {choosing && <PutInForm investments={data.investments} start={choosing.start} places={soldPlaces} toSpend={toSpend} onCancel={() => setChoosing(false)}
        onNew={() => { setChoosing(false); setAdding("deposit"); }} onSaved={async () => { setChoosing(false); await load(); }} />}
      {taking && canMove && <TakeOutForm investments={data.investments} need={taking === true ? null : taking}
        onCancel={() => { setTaking(false); if (asked) setParams({}, { replace: true }); }}
        onSaved={async () => {
          const need = taking === true ? null : taking;
          setTaking(false);
          setTaken({ text: need ? `${money(need.amount)} taken out into the ${placeName(need.place)}.` : "Money taken out recorded.", back: need?.back });
          if (asked) setParams({}, { replace: true });
          await load();
        }} />}
      {adding && <NewInvestmentForm funds={funds} kinds={data.kinds || []} thenAdd={adding === "deposit"} holder={adding === "own" ? OWN_ACCOUNT : BUSINESS_ACCOUNT}
        onCancel={() => setAdding(false)}
        onSaved={async (row) => {
          const deposit = adding === "deposit";
          const own = adding === "own";
          setAdding(false);
          await load();
          if (own) setInvesting(true);
          if (deposit && row?.id) setChoosing({ start: row.id });
        }} />}
      {data.investments.length > 0 && <BusinessStatement changed={data} />}
      {data.investments.length
        ? <ul className="loanList investList">{data.investments.map((i) => <InvestmentCard key={i.id} investment={i} moneySplit={accountSplit(i)} others={data.investments.filter((o) => o.id !== i.id)} funds={funds} places={soldPlaces}
          preset={preset?.id === i.id ? preset : null} month={data.this_month}
          canMove={canMove} canCorrect={can("accounting.reverse_cashentry")}
          canRemove={can("accounting.reverse_cashentry") && can("accounting.add_investment")} canRename={can("accounting.add_investment")} onChanged={async () => { setPreset(null); await load(); }} />)}</ul>
        : <Empty>No investment accounts yet. Add your MMF to start tracking what you put in, take out and earn.</Empty>}
      {(data.fund_checks || []).map((fund) => <FundCheckHistory key={fund.code} fund={fund} />)}
      {data.investments.length > 0 && <InvestmentAnalysis investments={data.investments} earningYear={Number(earning?.year) || 0} />}
      <InterestCalculator defaultRate={ratedAt != null ? Number(ratedAt) : ""} defaultTax={rated ? Number(rated.tax_rate) : 15} rateSource={ratedFrom} />
    </>
  );
}
