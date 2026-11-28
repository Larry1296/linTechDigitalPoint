import { Pager, usePages } from "../../components/Pager";
import { NotInvested } from "./NotInvested";
import { useEffect, useRef, useState } from "react";
import { api } from "../../core/api/client";
import { useAuth } from "../../core/auth/AuthContext";
import { businessCurrency } from "../../core/organization/presentation";
import { businessParts } from "../../core/organization/MoneyModeChoice";
import { askForm, confirmAction } from "../../core/ui/alerts";
import { Empty, ErrorState, Loading } from "../../components/States";
import { FormField } from "../../components/forms/FormField";
import { FormError } from "../../components/forms/FormNotice";
import { useLiveRefresh } from "../../core/data/liveRefresh";
import { InterestCalculator } from "./InterestCalculator";
import { InvestmentAnalysis } from "./InvestmentAnalysis";
import { TextArea } from "../../components/forms/TextBox";

// Each time money goes in or comes out, the owner says whose it is. The business's money comes from (or goes back to)
// one of its places and is still the business's while it is in the investment, so its money and figures stay as they
// are. The owner's own money never touches the business. All the interest is the business's profit.
const OWNER = "OWNER";
const BUSINESS = "BUSINESS";
// Whose account an investment is: the business's (its cost of goods waits there) or the owner's own (the profit goes there).
const BUSINESS_ACCOUNT = "BUSINESS";
const OWN_ACCOUNT = "OWN";
const isOwn = (investment) => investment.holder === OWN_ACCOUNT;
const PLACES = [["MPESA", "Lipa na M-Pesa till"], ["CASH", "Cash drawer"], ["BANK", "Bank"], ["OTHER", "Other money"]];
const placeName = (key) => (PLACES.find(([value]) => value === key)?.[1] || key).toLowerCase();
const APART = "The M-Pesa agency's cash and float are never used.";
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

// Where the business's money in its investments came from, line by line, so the owner sees it at a glance: each part's
// money put in (the shop's sales, services, the M-Pesa agency's commission) and the interest the investments earned.
// The shop's money is split, at its own figures since it started, into what the goods it sold had cost (the money that
// buys the stock again) and the gross profit on them. The lines add up to the business's money above them.
function BusinessSources({ total, breakdown }) {
  if (!breakdown) return null;
  const shopCost = breakdown.shop_cost;
  return (
    <section className="investSources" aria-label="Where the business's money came from">
      <header>
        <h2>Where the business's money came from</h2>
        <strong>{money(total)}</strong>
      </header>
      <dl>
        {breakdown.parts.map((part) => (
          <div key={part.unit} className="investSourceRow">
            <dt>{part.label}</dt><dd>{money(part.amount)}</dd>
            {part.unit === "SHOP" && shopCost != null && <>
              <dt className="investSourceSub">Cost of goods sold <small>buys the stock again</small></dt><dd className="investSourceSub">{money(shopCost)}</dd>
              <dt className="investSourceSub">Gross profit <small>{Number(breakdown.shop_margin)}% of what the shop sells</small></dt>
              <dd className="investSourceSub">{money(breakdown.shop_profit)}</dd>
            </>}
            {part.unit === "SHOP" && shopCost == null && Number(part.amount) > 0 &&
              <p className="investSourceSub muted">Cost of goods and gross profit show once the shop has sales.</p>}
          </div>
        ))}
        <div className="investSourceRow">
          <dt>Interest earned <small>after fees; all profit</small></dt><dd>{money(breakdown.interest)}</dd>
        </div>
      </dl>
    </section>
  );
}
const date = (value) => (value ? new Date(`${String(value).slice(0, 10)}T12:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "—");
const today = () => new Date().toLocaleDateString("en-CA");
// The business's money put in is only what its place holds: anything more is the owner's own money put in with it
// (2026-11-28, owner: "if anything is above, that is personal money invested"), and the place stops at zero.
const beyond = (label, expected, amount) => (Number(amount) > Number(Math.max(Number(expected) || 0, 0))
  ? ` ${label} holds ${money(Math.max(Number(expected) || 0, 0))} of the business's money; the other ${money(Number(amount) - Math.max(Number(expected) || 0, 0))} is recorded as your own money.`
  : "");
const percent = (value) => `${Number(value).toLocaleString(undefined, { maximumFractionDigits: 3 })}%`;

// The fund an account's name points to, as the server guesses it: "CIC MMF" follows CIC's shilling money market fund,
// "KCB MMF" KCB's; a dollar, equity or other fund of the same manager follows none.
const NOT_THE_MMF = ["dollar", "usd", "equity", "fixed", "balanced", "wealth", "global", "bond"];
export const guessFund = (name, funds) => {
  const words = String(name || "").toLowerCase().replace(/-/g, " ").split(/\s+/);
  if (words.some((w) => NOT_THE_MMF.includes(w))) return "";
  return funds.find((f) => String(f.short || "").toLowerCase().split(/\s+/).every((w) => words.includes(w)))?.code || "";
};
const rateOf = (investment) => investment.earning?.annual_rate ?? investment.fund?.annual_rate ?? investment.current_rate?.annual_rate;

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
    <form className="formCard" onSubmit={(event) => void submit(event)} aria-label="New investment">
      <h2>{thenAdd ? "Add money to a new investment" : "Add an investment account"}</h2>
      <fieldset disabled={busy} className="loanFields">
        <fieldset className="investWhose">
          <legend>Whose account is it?</legend>
          <label><input type="radio" name="holder-choice" checked={holder === BUSINESS_ACCOUNT} onChange={() => setHolder(BUSINESS_ACCOUNT)} /> The business's
            <small> · the cost of goods sold waits here to buy the stock again</small></label>
          <label><input type="radio" name="holder-choice" checked={holder === OWN_ACCOUNT} onChange={() => setHolder(OWN_ACCOUNT)} /> My own
            <small> · the profit from sales comes here; its interest is yours, not the business's</small></label>
        </fieldset>
        <FormField label="Where are you investing?">
          <select value={chosen} onChange={(event) => pick(event.target.value)}>
            {funds.map((f) => <option key={f.code} value={f.code}>
              {f.name}{f.annual_rate != null ? ` · ${percent(f.annual_rate)} a year now` : ""}</option>)}
            <option value="">Another fund, Sacco, bank or account (I'll enter the rate)</option>
          </select>
        </FormField>
        <FormField label="Name of the fund or account" name="name" required minLength={2} maxLength={120} placeholder="e.g. CIC MMF"
          autoComplete="off" value={name} onChange={(event) => setName(event.target.value)} />
        {!chosen && <FormField label="What kind is it?">
          <select value={kind} onChange={(event) => setKind(event.target.value)}>
            {kinds.map((k) => <option key={k.code} value={k.code}>{k.label}</option>)}
          </select>
        </FormField>}
        <FormField label="Account number (optional)" name="account_number" maxLength={60} autoComplete="off" />
        {!chosen && <FormField label="Yearly interest rate it pays now (%)" name="annual_rate" type="number" min="0" max="100" step="0.001"
          placeholder="e.g. 13.25 — the annual yield in the fund's app or SMS" />}
        <FormField label="Withholding tax on interest (%)" name="tax_rate" type="number" min="0" max="100" step="0.01" defaultValue="15" required />
        <FormField label="Note (optional)"><TextArea name="notes" maxLength={500} placeholder="e.g. withdraw takes 2 days" /></FormField>
      </fieldset>
      <Risk kind={risk} />
      {followed && <p className="muted">The app reads {followed.short}'s rate on its own website{followed.annual_rate == null ? " now" : ""} and checks it
        again every 10 days, so interest estimates stay right without a monthly check. You still record the balance from your statement now and then.</p>}
      <div className="actionRow">
        <button disabled={busy}>{thenAdd ? "Next: the amount" : "Add account"}</button>
        <button type="button" className="secondary" onClick={onCancel}>Cancel</button>
      </div>
      <FormError title="Could not add the account." message={error} />
    </form>
  );
}

// "Add money": into an investment already held, or a new one.
function AddMoneyChooser({ investments, onPick, onNew, onCancel }) {
  const [target, setTarget] = useState(investments[0] ? String(investments[0].id) : "new");
  const submit = (event) => {
    event.preventDefault();
    if (target === "new") onNew();
    else onPick(Number(target));
  };
  return (
    <form className="formCard investChooser" onSubmit={submit} aria-label="Add money to">
      <h2>Add money to</h2>
      <fieldset className="loanFields">
        <legend className="visuallyHidden">Add money to</legend>
        {investments.map((i) => (
          <label key={i.id} className="investChoice">
            <input type="radio" name="target" value={String(i.id)} checked={target === String(i.id)} onChange={() => setTarget(String(i.id))} />
            <span><b>{i.name}</b> · {money(i.estimate?.value ?? i.value)} now
              {rateOf(i) != null && ` · ${percent(rateOf(i))} a year`}{i.kind && ` · ${i.kind.risk_label.toLowerCase()} risk`}</span>
          </label>))}
        <label className="investChoice">
          <input type="radio" name="target" value="new" checked={target === "new"} onChange={() => setTarget("new")} />
          <span><b>A new investment</b> · CIC, KCB, Old Mutual and others, or another account</span>
        </label>
      </fieldset>
      <div className="actionRow">
        <button>Continue</button>
        <button type="button" className="secondary" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}

// Money put in or taken out, and whose it is: the business's (from or back to one of its places) or the owner's own.
function MoveForm({ investment, kind, preset, places = [], onSaved, onCancel }) {
  const { user } = useAuth();
  const parts = businessParts(user?.organization);
  const putIn = kind === "DEPOSIT";
  const ownAccount = isOwn(investment) && Number(investment.shop_value) <= 0;
  const [whose, setWhose] = useState(ownAccount ? OWNER : preset?.whose ?? (putIn || Number(investment.shop_value) > 0 ? BUSINESS : OWNER));
  const business = whose === BUSINESS;
  const holds = business ? investment.shop_value : investment.owner_value;
  const [amount, setAmount] = useState(preset?.amount ?? (putIn ? "" : String(Math.max(Number(holds) || 0, 0))));
  const [place, setPlace] = useState("MPESA");
  const [part, setPart] = useState(parts[0]?.key);
  // The business's money put in is all of it: everything the drawer, till and bank hold that was not invested yet goes
  // in together, whichever place it is sent from, so it is never less than that (2026-11-18, owner).
  const holding = business && putIn ? places.filter((p) => Number(p.expected) > 0) : [];
  const least = holding.reduce((sum, p) => sum + Number(p.expected), 0);
  useEffect(() => { if (least > 0) setAmount((now) => (Number(now) < least ? String(least) : now)); }, [least]);
  // Money taken out: standard (to the bank, free) or instant (straight away, for a charge that leaves the fund too).
  const [speed, setSpeed] = useState("");
  const [charge, setCharge] = useState("100");
  const instant = !putIn && speed === "INSTANT";
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const choose = (next) => {
    setWhose(next);
    if (!putIn) setAmount(String(Math.max(Number(next === BUSINESS ? investment.shop_value : investment.owner_value) || 0, 0)));
  };
  const submit = async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    const sum = money(values.amount);
    const title = business
      ? (putIn ? `Move ${sum} of the business's money from the ${placeName(place)} into ${investment.name}?` : `Take ${sum} of the business's money out of ${investment.name} back to the ${placeName(place)}?`)
      : (putIn ? `Add ${sum} of your own money to ${investment.name}?` : `Take ${sum} of your own money out of ${investment.name} to you?`);
    const text = (business
      ? (putIn
        ? `It stays the business's money, kept in the investment: ${least > 0 ? `${holding.map((p) => `the ${p.label.toLowerCase()} (${money(p.expected)})`).join(", ")} ${holding.length > 1 ? "are" : "is"} emptied` : "nothing was waiting in the drawer, till or bank"}, and the business's money, sales and profit stay as they are.`
          + (Number(values.amount) > least ? ` The other ${money(Number(values.amount) - least)} is more than the business held, so it is recorded as your own money.` : "")
        : `It stays the business's money: the ${placeName(place)} goes up by ${sum}, and the business's money, sales and profit stay as they are.`)
      : "It is not the business's money, so nothing in the business changes.")
      + (instant ? ` Instant: the ${money(charge)} charge also leaves ${investment.name}, from your own money, so it goes down by ${money(Number(values.amount) + Number(charge))}.`
        : !putIn ? " Standard, to the bank: no charge." : "");
    if (!(await confirmAction({ title, text, confirmButtonText: putIn ? "Record money added" : "Record money taken out" }))) return;
    setBusy(true);
    setError("");
    try {
      await api(`/api/v1/accounting/investments/${investment.id}/move/`, { method: "POST",
        body: JSON.stringify({ ...values, kind, source: whose, ...(business ? { place } : {}), ...(putIn ? {} : { speed, charge: instant ? charge : null }),
          idempotency_key: crypto.randomUUID() }) });
      await onSaved();
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };
  return (
    <form className="loanRepay" onSubmit={(event) => void submit(event)} aria-label={putIn ? "Add money" : "Take money out"}>
      <fieldset disabled={busy} className="loanFields">
        {ownAccount ? <p className="muted">Your own account: only your own money goes in or comes out. The profit from sales comes in with
          “Invest what was sold” at the top of the page.</p> : <fieldset className="investWhose">
          <legend>Whose money {putIn ? "is it" : "is coming out"}?</legend>
          <label><input type="radio" name="whose" checked={business} onChange={() => choose(BUSINESS)} /> The business's money
            {!putIn && <small> · {money(investment.shop_value)} in it</small>}</label>
          <label><input type="radio" name="whose" checked={!business} onChange={() => choose(OWNER)} /> My own money
            {!putIn && <small> · {money(investment.owner_value)} in it</small>}</label>
        </fieldset>}
        {business && <FormField label={putIn ? "Sent from" : "Put back into"}>
          <select value={place} onChange={(event) => setPlace(event.target.value)}>
            {PLACES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </FormField>}
        {business && parts.length > 1 && <FormField label="Which part's money">
          <select name="unit" value={part} onChange={(event) => setPart(event.target.value)}>{parts.map((part) => <option key={part.key} value={part.key}>{part.name}</option>)}</select>
        </FormField>}
        <FormField label={`Amount (${businessCurrency()})`} name="amount" type="number" min={least > 0 ? String(least) : "0.01"} step="0.01"
          max={putIn ? undefined : Math.max(Number(holds) || 0, 0)} value={amount} onChange={(event) => setAmount(event.target.value)} required />
        {business && putIn && <p className="muted">{least > 0
          ? <>Everything sold and not invested yet goes in together: {holding.map((p) => `${p.label.toLowerCase()} ${money(p.expected)}`).join(", ")}, {money(least)} in all.
            Put in at least that; the drawer, till and bank are all emptied, so what shows there later is only money sold after this.</>
          : "The drawer, till and bank hold nothing that is not invested yet: anything you put in now is recorded as your own money."}</p>}
        {business && putIn && Number(amount) > 0 && <p className="investSplit">
          Business money {money(Math.min(Number(amount), Math.max(least, 0)))}
          {Number(amount) > least ? <> + your own money added {money(Number(amount) - Math.max(least, 0))}</> : null}
          {" "}= {money(amount)} into {investment.name}</p>}
        <p className="muted">{business
          ? `Still the business's money while it is in the investment, so its money and each part's figures stay the same. ${APART}`
          : `Not the business's money: nothing in the business changes. ${APART}`}</p>
        {!putIn && <fieldset className="investWhose">
          <legend>How was it taken out?</legend>
          <label><input type="radio" name="speed" value="STANDARD" checked={speed === "STANDARD"} onChange={() => setSpeed("STANDARD")} required /> Standard, to the bank
            <small> · free, takes a day or two</small></label>
          <label><input type="radio" name="speed" value="INSTANT" checked={instant} onChange={() => setSpeed("INSTANT")} /> Instant
            <small> · straight away, for a charge</small></label>
        </fieldset>}
        {instant && <FormField label={`Instant charge (${businessCurrency()})`} name="charge" type="number" min="0" step="0.01" value={charge}
          onChange={(event) => setCharge(event.target.value)} required />}
        {instant && <p className="muted">The charge leaves {investment.name} too, paid from your own money in it: the fund goes down by the amount and the charge.</p>}
        <FormField label={putIn ? "Date the money went in" : "Date the money came out"} name="occurred_on" type="date" max={today()} defaultValue={today()} required />
        {putIn && <p className="muted">Already invested earlier? Choose the day it really went in: interest is worked out from that day.</p>}
        <FormField label="Transaction code or reference (optional)" name="reference" maxLength={120} autoComplete="off" />
        <FormField label="Note (optional)" name="note" maxLength={500} autoComplete="off" />
      </fieldset>
      {!putIn && <p className="muted">Paying a supplier for stock? Record it when you receive the stock: choose
        “Paid the supplier now → from my investment”. The business's money in it pays first, so the withdrawal and the stock it paid for are linked.</p>}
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
    <form className="loanRepay" onSubmit={(event) => void submit(event)} aria-label="Record statement balance">
      <fieldset disabled={busy} className="loanFields">
        <fieldset className="investWhose">
          <legend>What does the statement give?</legend>
          <label><input type="radio" name="mode" checked={mode === "BALANCE"} onChange={() => setMode("BALANCE")} /> The balance on its date</label>
          <label><input type="radio" name="mode" checked={mode === "INTEREST"} onChange={() => setMode("INTEREST")} /> The interest earned for a month</label>
        </fieldset>
        {mode === "BALANCE" ? <>
          <FormField key="balance" label={`Balance on the statement or app (${businessCurrency()})`} name="balance" type="number" min="0" step="0.01" required />
          <FormField label="Statement date (the date printed on it)" name="occurred_on" type="date" max={today()} value={day}
            onChange={(event) => setDay(event.target.value || today())} required />
        </> : <>
          <FormField key="interest" label={`Interest earned (${businessCurrency()}, after tax; below zero for fees)`} name="interest" type="number" step="0.01" required />
          <FormField label="For the month" name="month" type="month" max={thisMonth()} value={month}
            onChange={(event) => setMonth(event.target.value || thisMonth())} required />
        </>}
        <FormField label="Note (optional)" name="note" maxLength={500} autoComplete="off" />
      </fieldset>
      {mode === "BALANCE"
        ? <p className="muted">On {date(day)} the app expects {money(expected)}. The difference is the interest (or fees if lower), and it goes into the business's profit.
          {later && ` Money put in or taken out after ${date(day)} is left out, since the statement does not include it.`}</p>
        : <p className="muted">Recorded on {date(monthEnd(month))}: {investment.name} then holds {money(expected)} plus this interest. Use this when the
          statement lists the interest, or the balance already includes money moved since.</p>}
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
    <form className="loanRepay" onSubmit={(event) => void submit(event)} aria-label="Monthly check">
      <h4 className="investFormTitle">Monthly check · {month}</h4>
      <fieldset disabled={busy} className="loanFields">
        <FormField label="Yearly rate it pays now (%)" name="annual_rate" type="number" min="0" max="100" step="0.001" required
          defaultValue={investment.current_rate ? Number(investment.current_rate.annual_rate) : undefined} placeholder="e.g. 13.25" />
        <FormField label={`Balance on the statement or app today (${businessCurrency()}, optional)`} name="balance" type="number" min="0" step="0.01"
          placeholder={estimate ? `About ${Number(estimate.value).toLocaleString()} expected` : undefined} />
        <FormField label="Note (optional)" name="note" maxLength={500} autoComplete="off" />
      </fieldset>
      <p className="muted">Use the annual yield shown in the fund's app, statement or SMS. The app records {money(investment.value)};
        {estimate ? ` with about ${money(estimate.net)} interest since ${date(estimate.since)}, expect around ${money(estimate.value)}.` : " a balance above that is interest earned."}</p>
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
      text: code ? "The app reads the rate on the fund's website and checks it again every 10 days. Estimates use each rate from its date."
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

// What each place expects: {key: "amount"}.
const fill = (places) => Object.fromEntries(places.map((p) => [p.key, Number(p.expected) > 0 ? String(Number(p.expected)) : ""]));

// The business's money put into the fund from several places at once. Each place starts at what the app expects there;
// each amount is a real deposit: the place goes down and the fund goes up by exactly that much. Nothing cancels it.
function BusinessMoneyForm({ investment, places, onSaved, onCancel }) {
  const [amounts, setAmounts] = useState(() => fill(places));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const total = Object.values(amounts).reduce((sum, value) => sum + (Number(value) || 0), 0);
  const key = useRef(crypto.randomUUID());
  const submit = async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    if (!(await confirmAction({ title: `Put ${money(total)} of the business's money into ${investment.name}?`,
      text: `The till, drawer or bank goes down by it, and ${investment.name} goes up by ${money(total)}. Sales and profit stay as they are.`
        + places.map((p) => beyond(p.label, p.expected, amounts[p.key])).join(""),
      confirmButtonText: "Put it in" }))) return;
    setBusy(true); setError("");
    try {
      await api(`/api/v1/accounting/investments/${investment.id}/business-money/`, { method: "POST", body: JSON.stringify({
        amounts: Object.fromEntries(Object.entries(amounts).filter(([, value]) => Number(value) > 0)), occurred_on: values.occurred_on, idempotency_key: key.current }) });
      await onSaved();
    } catch (err) { setError(err.message); setBusy(false); }
  };
  return (
    <form className="loanRepay" onSubmit={(event) => void submit(event)} aria-label="Put in the business's money">
      <h4 className="investFormTitle">Put in the business's money</h4>
      <p className="muted">The business's money (what it sold and earned, less what it spent) you are sending to {investment.name}. Each place shows
        what it holds that is not invested yet: everything goes in together, so every place holding money is included and emptied. Enter at least what each holds; anything more is recorded as your own money.</p>
      <fieldset disabled={busy} className="loanFields">
        {places.map((p) => <FormField key={p.key} label={`From ${p.label.toLowerCase()} (holds ${money(p.expected)})`} type="number"
          min={Number(p.expected) > 0 ? String(Number(p.expected)) : "0"} step="0.01"
          value={amounts[p.key]} onChange={(event) => setAmounts({ ...amounts, [p.key]: event.target.value })} />)}
        <FormField label="Date" name="occurred_on" type="date" max={today()} defaultValue={today()} required />
      </fieldset>
      <p className="muted">Together {money(total)}: {investment.name} goes up by that much.</p>
      <div className="actionRow">
        <button disabled={busy || total <= 0}>Put it in</button>
        <button type="button" className="secondary" onClick={onCancel}>Cancel</button>
      </div>
      <FormError title="Could not record it." message={error} />
    </form>
  );
}

// Everything sold and not invested yet goes in, in two parts: what the goods had cost into the business's account (to
// buy the stock again) and the profit into your own. The profit is worked out from each sale's cost; you may take less
// of it, and the rest stays with the business. Services and commission are all profit; running costs paid from the
// drawer come off the profit.
function InvestSoldForm({ split, investments, canRename, onSaved, onChanged, onCancel, onAddOwn }) {
  const businessFunds = investments.filter((i) => !isOwn(i));
  const ownFunds = investments.filter(isOwn);
  const held = Number(split?.held || 0);
  const [business, setBusiness] = useState(businessFunds[0] ? String(businessFunds[0].id) : "");
  const [own, setOwn] = useState(ownFunds[0] ? String(ownFunds[0].id) : "");
  const [profit, setProfit] = useState(String(Number(split?.profit || 0)));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const taken = Math.min(Math.max(Number(profit) || 0, 0), held);
  const cost = Math.round((held - taken) * 100) / 100;
  const name = (list, id) => list.find((i) => String(i.id) === id)?.name;
  const submit = async (event) => {
    event.preventDefault();
    const day = new FormData(event.currentTarget).get("occurred_on");
    const parts = [taken > 0 && `${money(taken)} profit into ${name(ownFunds, own)}`, cost > 0 && `${money(cost)} cost of goods into ${name(businessFunds, business)}`].filter(Boolean);
    if (!(await confirmAction({ title: `Invest ${money(held)}: ${parts.join(" and ")}?`,
      text: "The drawer, till and bank are emptied. The cost of goods stays the business's money, kept to buy the stock again. "
        + (taken > 0 ? "The profit becomes your own money: the business's money goes down by it, its profit stays as it is." : ""),
      confirmButtonText: "Invest it" }))) return;
    setBusy(true);
    setError("");
    try {
      await api("/api/v1/accounting/investments/sold/", { method: "POST", body: JSON.stringify({ business_fund: Number(business),
        own_fund: own ? Number(own) : null, profit: taken, occurred_on: day, idempotency_key: crypto.randomUUID() }) });
      await onSaved();
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };
  if (!businessFunds.length) return <section className="formCard" aria-label="Invest what was sold">
    <h2>Invest what was sold</h2>
    <p>Add the business's account first: the cost of goods sold goes there.</p>
    <div className="actionRow"><button type="button" className="secondary" onClick={onCancel}>Close</button></div>
  </section>;
  const needOwn = taken > 0 && !ownFunds.length;
  // An account that already holds your own money (business and own money kept together) becomes your own: its business
  // money moves to the business's other account first, then it is marked as yours, in one step.
  const mixed = needOwn && canRename ? businessFunds.filter((i) => Number(i.owner_value) > 0.004
    && (Number(i.shop_value) <= 0.004 || businessFunds.some((other) => other.id !== i.id))) : [];
  const makeOwn = async (account) => {
    const target = businessFunds.find((i) => i.id !== account.id);
    const business = Number(account.shop_value) > 0.004;
    if (business && !target) { setError(`Add the business's own account first: the business's ${money(account.shop_value)} in ${account.name} moves there.`); return; }
    if (!(await confirmAction({ title: `Make ${account.name} your own account?`,
      text: (business ? `The business's ${money(account.shop_value)} in it (with its interest) moves to ${target.name}, staying the business's money. ` : "")
        + `${account.name} keeps your own ${money(account.owner_value)}, and the interest it earns from now on is yours.`,
      confirmButtonText: "Make it my own" }))) return;
    setBusy(true);
    setError("");
    try {
      if (business) await api(`/api/v1/accounting/investments/${account.id}/transfer/`, { method: "POST", body: JSON.stringify({
        to: target.id, amount: String(Number(account.shop_value)), whose: BUSINESS, make_own: true, idempotency_key: crypto.randomUUID() }) });
      else await api(`/api/v1/accounting/investments/${account.id}/holder/`, { method: "POST", body: JSON.stringify({ holder: OWN_ACCOUNT }) });
      await onChanged();
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };
  return (
    <form className="formCard" onSubmit={(event) => void submit(event)} aria-label="Invest what was sold">
      <h2>Invest what was sold</h2>
      <p className="muted">{money(held)} was sold and is not invested yet. Of it, the goods had cost {money(split.cost)} and the profit is {money(split.profit)}
        {Number(split.running_costs) > 0.004 ? ` (after ${money(split.running_costs)} running costs paid from it)` : ""}.</p>
      <fieldset disabled={busy} className="loanFields">
        <FormField label={`Profit to your own account (${businessCurrency()})`} type="number" min="0" max={String(held)} step="0.01" value={profit}
          onChange={(event) => setProfit(event.target.value)} required />
        {taken < Number(split.profit) - 0.004 && <p className="muted">Taking less: the other {money(Number(split.profit) - taken)} stays with the business, with the cost of goods.</p>}
        {ownFunds.length > 0 && taken > 0 && <FormField label="Your own account">
          <select value={own} onChange={(event) => setOwn(event.target.value)}>
            {ownFunds.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}</select>
        </FormField>}
        <FormField label={`Cost of goods to the business's account: ${money(cost)}`}>
          <select value={business} onChange={(event) => setBusiness(event.target.value)}>
            {businessFunds.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}</select>
        </FormField>
        <FormField label="Date the money went in" name="occurred_on" type="date" max={today()} defaultValue={today()} required />
      </fieldset>
      <dl className="investSoldParts">
        <div><dt>Profit → your own account<small>Yours: out of the business's books from now on</small></dt><dd>{money(taken)}</dd></div>
        <div><dt>Cost of goods → the business's account<small>Still the business's money, to buy the stock again</small></dt><dd>{money(cost)}</dd></div>
      </dl>
      {needOwn && (mixed.length
        ? <p className="investWarning">No account is marked as your own yet. {mixed.map((i) => i.name).join(" and ")} already {mixed.length > 1 ? "hold" : "holds"} your
          own money: make it your own{Number(mixed[0].shop_value) > 0.004 ? `, and the business's ${money(mixed[0].shop_value)} in it moves to ${businessFunds.find((i) => i.id !== mixed[0].id)?.name || "the business's other account"}` : ""}.</p>
        : <p className="investWarning">You have no account marked as your own yet. Add it, then come back here.</p>)}
      <div className="actionRow">
        {needOwn ? <>
          {mixed.map((i) => <button key={i.id} type="button" disabled={busy} onClick={() => void makeOwn(i)}>Make {i.name} my own</button>)}
          <button type="button" className={mixed.length ? "secondary" : undefined} onClick={onAddOwn}>Add {mixed.length ? "another" : "my own"} account</button>
        </> : <button disabled={busy}>Invest it</button>}
        <button type="button" className="secondary" onClick={onCancel}>Cancel</button>
      </div>
      <FormError title="Could not invest it." message={error} />
    </form>
  );
}

// Money moved from this account to another, staying whose it was: the business's money to the business's new account,
// or your own to yours. Moving all the business's money out can make this one your own account in the same step.
function TransferForm({ investment, others, canRename, onSaved, onCancel }) {
  const business = Number(investment.shop_value) > 0.004;
  const [whose, setWhose] = useState(business ? BUSINESS : OWNER);
  const targets = others.filter((i) => whose === OWNER || !isOwn(i));
  const [to, setTo] = useState(targets[0] ? String(targets[0].id) : "");
  const holds = Math.max(Number(whose === BUSINESS ? investment.shop_value : investment.owner_value) || 0, 0);
  const [amount, setAmount] = useState(String(holds));
  const [makeOwn, setMakeOwn] = useState(canRename && whose === BUSINESS && !isOwn(investment));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const all = whose === BUSINESS && Math.abs(Number(amount) - holds) < 0.005;
  const choose = (next) => {
    setWhose(next);
    const left = others.filter((i) => next === OWNER || !isOwn(i));
    if (!left.some((i) => String(i.id) === to)) setTo(left[0] ? String(left[0].id) : "");
    setAmount(String(Math.max(Number(next === BUSINESS ? investment.shop_value : investment.owner_value) || 0, 0)));
  };
  const target = others.find((i) => String(i.id) === to);
  const submit = async (event) => {
    event.preventDefault();
    const day = new FormData(event.currentTarget).get("occurred_on");
    const own = makeOwn && all;
    if (!(await confirmAction({ title: `Move ${money(amount)} of ${whose === BUSINESS ? "the business's" : "your own"} money from ${investment.name} to ${target?.name}?`,
      text: `It stays ${whose === BUSINESS ? "the business's money: its money, sales and profit do not change" : "your own money, out of the business's books"}.`
        + (own ? ` ${investment.name} then becomes your own account: the interest it earns from now on is yours.` : ""),
      confirmButtonText: "Move it" }))) return;
    setBusy(true);
    setError("");
    try {
      await api(`/api/v1/accounting/investments/${investment.id}/transfer/`, { method: "POST", body: JSON.stringify({
        to: Number(to), amount, whose, occurred_on: day, make_own: own, idempotency_key: crypto.randomUUID() }) });
      await onSaved();
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };
  return (
    <form className="loanRepay" onSubmit={(event) => void submit(event)} aria-label="Move to another account">
      <fieldset disabled={busy} className="loanFields">
        <fieldset className="investWhose">
          <legend>Whose money is moving?</legend>
          <label><input type="radio" name="transfer-whose" checked={whose === BUSINESS} disabled={!business} onChange={() => choose(BUSINESS)} /> The business's money
            <small> · {money(investment.shop_value)} in it, with its interest</small></label>
          <label><input type="radio" name="transfer-whose" checked={whose === OWNER} onChange={() => choose(OWNER)} /> My own money
            <small> · {money(investment.owner_value)} in it</small></label>
        </fieldset>
        <FormField label="Move it to">
          <select value={to} onChange={(event) => setTo(event.target.value)} required>
            {targets.map((i) => <option key={i.id} value={i.id}>{i.name}{isOwn(i) ? " (your own)" : " (business)"}</option>)}
          </select>
        </FormField>
        <FormField label={`Amount (${businessCurrency()})`} type="number" min="0.01" max={String(holds)} step="0.01" value={amount}
          onChange={(event) => setAmount(event.target.value)} required />
        <FormField label="Date it moved" name="occurred_on" type="date" max={today()} defaultValue={today()} required />
        {canRename && whose === BUSINESS && !isOwn(investment) && <label className="checkRow">
          <input type="checkbox" checked={makeOwn && all} disabled={!all} onChange={(event) => setMakeOwn(event.target.checked)} />
          Then make {investment.name} my own account{!all ? " (only when all the business's money moves)" : ""}</label>}
      </fieldset>
      {!targets.length && <p className="investWarning">{whose === BUSINESS ? "Add the business's other account first." : "Add the other account first."}</p>}
      <div className="actionRow">
        <button disabled={busy || !targets.length}>Move it</button>
        <button type="button" className="secondary" onClick={onCancel}>Cancel</button>
      </div>
      <FormError title="Could not move it." message={error} />
    </form>
  );
}

function InvestmentCard({ investment, others = [], funds, places = [], preset, month, canMove, canCorrect, canRemove, canRename, onChanged }) {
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
    setForm(preset.kind || "DEPOSIT");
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
      text: own ? "The profit from sales can then go into it, and the interest it earns from now on is yours, not the business's profit."
        : "The cost of goods sold can then go into it, and the interest it earns from now on is the business's profit.",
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
      text: `The investment's value goes back to what it was${m.kind === "INTEREST" || m.kind === "FEE" ? ", and the business's profit with it" : ""}. ${APART}`,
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
        <div className="loanFigureWide"><dt>Total invested</dt><dd><strong>{money(investment.value)}</strong> <small>with interest; matches the statement</small></dd></div>
        {Number(investment.value) > 0 && <div className="loanFigureWide"><dt>Whose it is</dt>
          <dd>Business {money(investment.shop_value)} · Your own {money(investment.owner_value)}</dd></div>}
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
              <td data-label="What">{m.switch ? "Marked as the business's money" : m.charge_of ? "Instant withdrawal charge"
                : m.transfer ? (m.kind === "DEPOSIT" ? "Moved in" : "Moved out") : KIND[m.kind]}
                {m.speed && <small> · {m.speed === "INSTANT" ? "instant" : "standard, to the bank"}</small>}{m.statement_balance ? <small> · statement {money(m.statement_balance)}</small> : null}
                {m.purchase && <small className="investPurchase"> · paid for stock {m.purchase.receipt_number}{m.purchase.supplier && ` (${m.purchase.supplier})`}</small>}</td>
              <td data-label="Amount">{money(m.amount)}{m.switch && <small> · already in it</small>}
                {m.reversed_at && <small> · undone ({m.reverse_reason})</small>}</td>
              <td data-label="From / to">{m.transfer ? <>{m.whose === BUSINESS ? "Business" : "My own"}<small> · {m.note.split(":")[0].replace(/^Moved (to|from) /, "")}</small></>
                : m.whose === BUSINESS ? (m.kind === "DEPOSIT" || m.kind === "WITHDRAWAL" ? <>Business<small> · {placeName(m.source)}</small></> : "Business")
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
        : form === "DEPOSIT" || form === "WITHDRAWAL"
        ? <MoveForm key={preset?.nonce ?? form} investment={investment} kind={form}
          preset={form === "DEPOSIT" ? preset : null} places={places} onCancel={() => setForm(null)} onSaved={done} />
        : form === "STATEMENT"
          ? <StatementForm investment={investment} onCancel={() => setForm(null)} onSaved={done} />
        : form === "TRANSFER"
          ? <TransferForm investment={investment} others={others} canRename={canRename} onCancel={() => setForm(null)} onSaved={done} />
        : form === "BUSINESS"
          ? <BusinessMoneyForm investment={investment} places={places} onCancel={() => setForm(null)} onSaved={done} />
          : canMove && <div className="actionRow">
            {!automatic && <button type="button" className={investment.check_due ? undefined : "secondary"} onClick={() => setForm("MONTHLY")}>Monthly check</button>}
            <button type="button" onClick={() => setForm("DEPOSIT")}>Add money</button>
            <button type="button" className="secondary" disabled={Number(investment.value) <= 0} onClick={() => setForm("WITHDRAWAL")}>Take money out</button>
            <button type="button" className="secondary" onClick={() => setForm("STATEMENT")}>Update from statement</button>
            {others.length > 0 && Number(investment.value) > 0 && <button type="button" className="secondary" onClick={() => setForm("TRANSFER")}>Move to another account</button>}
            {places.length > 0 && !isOwn(investment) && <button type="button" className="secondary" onClick={() => setForm("BUSINESS")}>Put in the business's money</button>}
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

export function InvestmentsPage() {
  const { user } = useAuth();
  const can = (permission) => Boolean(user?.permissions?.includes(permission));
  const [data, setData] = useState();
  const [error, setError] = useState("");
  const [adding, setAdding] = useState(false); // true, or "deposit" when money goes in once it is added
  const [choosing, setChoosing] = useState(false);
  const [preset, setPreset] = useState(null);
  const [investing, setInvesting] = useState(false);
  const load = async () => {
    try {
      setData(await api("/api/v1/accounting/investments/"));
      setError("");
    } catch (err) {
      setError(err.message);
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
  return (
    <>
      <div className="loanSummary">
        <h1>Investments</h1>
        {!adding && !choosing && !investing && <div className="actionRow">
          {canMove && Number(split?.held) > 0.004 && <button type="button" onClick={() => setInvesting(true)}>Invest what was sold</button>}
          {canMove && <button type="button" className={Number(split?.held) > 0.004 ? "secondary" : undefined} onClick={() => setChoosing(true)}>Add money</button>}
          {can("accounting.add_investment") && <button type="button" className="secondary" onClick={() => setAdding(true)}>Add investment account</button>}
        </div>}
      </div>
      <p className="muted">Money kept earning in a fund such as an MMF until it is needed. Say whose it is each time: the business's
        stays the business's, yours stays out of its books. Interest in the business's accounts is its profit; in your own account it is yours.
        “Invest what was sold” sends the cost of goods to the business's account and the profit to yours.</p>
      <div className="metrics investMetrics">
        <article><span>Total invested</span><strong>{money(data.total_value)}</strong>
          <small>{money(data.invested)} put in + {money(data.interest_earned)} interest; matches the statement</small></article>
        {data.worth_today != null && Number(data.worth_today) !== Number(data.total_value) &&
          <article><span>Worth today</span><strong>{money(data.worth_today)}</strong>
            <small>+ {money(data.estimated_interest)} interest since the statement</small></article>}
        {Number(data.total_value) > 0 && <>
          <article><span>The business's money</span><strong>{money(data.shop_value)}</strong>
            <small>From its parts, plus all interest; the lines are below</small>
            <MoneySplit split={data.business_money_split?.in_investments} interest={data.business_money_split?.interest} /></article>
          <article><span>Your own money</span><strong>{money(data.owner_value)}</strong>
            <small>Kept out of the business's books</small></article>
        </>}
        {data.business_in_places != null && <NotInvested total={data.business_in_places}
          places={(data.business_places || []).map((place) => ({ label: place.label, amount: place.expected }))} split={split} money={money} />}
      </div>
      {Number(data.shop_value) > 0 && <BusinessSources total={data.shop_value} breakdown={data.business_breakdown} />}
      {due.length > 0 && <section className="investReminder" role="status" aria-label="Monthly check due">
        <div>
          <b>Monthly check due for {data.this_month}</b>
          <p>Record the rate {due.map((i) => i.name).join(" and ")} {due.length > 1 ? "pay" : "pays"} now, and the balance if you have the statement,
            so estimates and interest stay right.</p>
        </div>
        {canMove && <button type="button" onClick={() => setPreset({ id: due[0].id, kind: "MONTHLY", nonce: Date.now() })}>
          Do the check{due.length > 1 ? ` for ${due[0].name}` : ""}</button>}
      </section>}
      {investing && <InvestSoldForm key={data.investments.map((i) => `${i.id}${i.holder}`).join()} split={split} investments={data.investments}
        canRename={can("accounting.add_investment")} onChanged={load} onCancel={() => setInvesting(false)}
        onAddOwn={() => { setInvesting(false); setAdding("own"); }}
        onSaved={async () => { setInvesting(false); await load(); }} />}
      {choosing && <AddMoneyChooser investments={data.investments} onCancel={() => setChoosing(false)}
        onPick={(id) => { setChoosing(false); setPreset({ id, kind: "DEPOSIT", nonce: Date.now() }); }}
        onNew={() => { setChoosing(false); setAdding("deposit"); }} />}
      {adding && <NewInvestmentForm funds={funds} kinds={data.kinds || []} thenAdd={adding === "deposit"} holder={adding === "own" ? OWN_ACCOUNT : BUSINESS_ACCOUNT}
        onCancel={() => setAdding(false)}
        onSaved={async (row) => {
          const deposit = adding === "deposit";
          const own = adding === "own";
          setAdding(false);
          await load();
          if (own) setInvesting(true);
          if (deposit && row?.id) setPreset({ id: row.id, kind: "DEPOSIT", nonce: Date.now() });
        }} />}
      {data.investments.length
        ? <ul className="loanList investList">{data.investments.map((i) => <InvestmentCard key={i.id} investment={i} others={data.investments.filter((o) => o.id !== i.id)} funds={funds} places={data.business_places || []}
          preset={preset?.id === i.id ? preset : null} month={data.this_month}
          canMove={canMove} canCorrect={can("accounting.reverse_cashentry")}
          canRemove={can("accounting.reverse_cashentry") && can("accounting.add_investment")} canRename={can("accounting.add_investment")} onChanged={async () => { setPreset(null); await load(); }} />)}</ul>
        : <Empty>No investment accounts yet. Add your MMF to start tracking what you put in, take out and earn.</Empty>}
      {data.investments.length > 0 && <InvestmentAnalysis investments={data.investments} earningYear={Number(earning?.year) || 0} />}
      <InterestCalculator defaultRate={ratedAt != null ? Number(ratedAt) : ""} defaultTax={rated ? Number(rated.tax_rate) : 15} rateSource={ratedFrom} />
    </>
  );
}
