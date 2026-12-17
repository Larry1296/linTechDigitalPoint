import { useEffect, useRef, useState } from "react";
import { api } from "../../core/api/client";
import { businessCurrency } from "../../core/organization/presentation";
import { FormField } from "../../components/forms/FormField";
import { FormError } from "../../components/forms/FormNotice";

const money = (value) => `${businessCurrency()} ${Number(value || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const cents = (value) => Math.round(Number(value || 0) * 100);
const today = () => new Date().toLocaleDateString("en-CA");
const day = (value) => new Date(`${String(value).slice(0, 10)}T12:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" });
const isOwn = (account) => account.holder === "OWN";
const KIND = { DEPOSIT: "Put in", WITHDRAWAL: "Taken out", INTEREST: "Interest", FEE: "Fees or loss" };

// What a difference can be: money the fund has less of than the app, or more of, in the business's account or your own.
const answersFor = (account, left, short) => left < 0
  ? isOwn(account)
    ? [["OUT", "I took it out, or it was never sent"]]
    : [["CASH", "It was not sent: it is in the cash drawer"], ["MPESA", "It was not sent: it is in the Lipa na M-Pesa till"],
      ["BANK", "It was not sent: it is in the bank"], ["TAKEN", "I took it for myself"], ["CHARGE", `${short} charged it`]]
  : [["SOLD", `It is the business's money from the drawer, till or bank${isOwn(account) ? ", taken by me" : ""}`],
    ["MINE", isOwn(account) ? "It is my own money, put in" : "It is my own money, put into the business"]];

// The fund's charge for money sent to the phone, when that is exactly what is missing: [how many withdrawals, words].
function phoneCharge(account, left, short) {
  const each = cents(account.phone?.charge), sent = account.phone?.sent || [], count = each ? -left / each : 0;
  if (!(count >= 1 && Number.isInteger(count) && count <= sent.length)) return null;
  return `${short}'s ${money(account.phone.charge)} charge for sending ${sent.slice(0, count).map((m) => `${money(m.amount)} (${day(m.occurred_on)})`).join(" and ")} straight to the phone`;
}

// Each account's balance at the fund beside the app's.
function Compared({ accounts, short }) {
  return (
    <table className="loanRepayments stackTable">
      <thead><tr><th>Account</th><th>{short} shows</th><th>The app has</th><th>Difference</th></tr></thead>
      <tbody>{accounts.map((a) => (
        <tr key={a.investment}>
          <th scope="row" data-label="Account">{a.name}</th><td data-label={`${short} shows`}>{money(a.shown)}</td><td data-label="The app has">{money(a.recorded)}</td>
          <td data-label="Difference">{!cents(a.gap) ? "Same" : `${money(Math.abs(a.gap))} ${Number(a.gap) < 0 ? "less" : "more"}`}
            {cents(a.was) !== 0 && <small> · was {money(Math.abs(a.was))} {Number(a.was) < 0 ? "less" : "more"}</small>}
          {cents(a.interest) > 0 && <small> · interest of {day(a.interest_on)}</small>}</td>
        </tr>))}</tbody>
    </table>
  );
}

// Each account beside what the fund's own app shows for it (2026-12-12, owner: "align it with the app records and block
// the loop holes"). A difference is never taken for interest unless the month's interest is due: the owner says what it
// was, and every account then holds exactly what the fund shows.
// Any difference, even one left for later, needs an explanation in the owner's words (2026-12-12, owner: "i provide a
// mandatory meaningful explanation"); interest that was due explains itself.
export function FundCheckForm({ accounts, short, surprise = false, onDone, onCancel }) {
  const [shown, setShown] = useState({});
  const [seen, setSeen] = useState(null);
  const [moved, setMoved] = useState(null);
  const [answers, setAnswers] = useState({});
  const [on, setOn] = useState(today());
  const [explanation, setExplanation] = useState("");
  // What the check found, once it is saved: it stays on the screen until the owner clicks OK.
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const section = useRef(null);
  useEffect(() => { section.current?.scrollIntoView?.({ behavior: "smooth", block: "start" }); }, []);
  const url = `/api/v1/accounting/investments/${accounts[0].id}/fund-check/`;
  const send = (body) => api(url, { method: "POST", body: JSON.stringify({ balances: shown, ...body }) });
  const save = (result, extra = {}) => send({ recorded: Object.fromEntries(result.accounts.map((a) => [a.investment, a.recorded])),
    idempotency_key: crypto.randomUUID(), ...extra });
  const run = async (work) => {
    setBusy(true);
    setError("");
    try { await work(); } catch (err) { setError(err.message); }
    setBusy(false);
  };
  const compare = (event) => {
    event.preventDefault();
    void run(async () => {
      const result = await send({ preview: true });
      if (result.agrees) {
        await save(result);
        setResult({ title: `${short} and the app agree`, text: "Every account is the same. The check is saved.", accounts: result.accounts });
        return;
      }
      setMoved(result.moves.length ? null : true);
      setAnswers({});
      setSeen(result);
    });
  };
  // What is left of each account's difference once interest and money in the other account are counted.
  const left = {};
  for (const a of seen?.accounts || []) left[a.investment] = cents(a.left);
  if (moved) for (const m of seen?.moves || []) { left[m.from] += cents(m.amount); left[m.to] -= cents(m.amount); }
  const asked = seen && moved !== null ? seen.accounts.filter((a) => left[a.investment]) : [];
  // The charge for money sent to the phone explains itself.
  const known = asked.length > 0 && !(moved && seen.moves.length) && asked.every((a) => answers[a.investment] === "PHONE");
  const explained = known || !seen?.explain || explanation.trim().length >= 15;
  const ready = explained && moved !== null && asked.every((a) => answers[a.investment]);
  const settle = (event) => {
    event.preventDefault();
    void run(async () => {
      await save(seen, { explanation, moved, answers: Object.fromEntries(asked.map((a) => [a.investment, answers[a.investment]])), occurred_on: on });
      setResult({ title: `The app now matches ${short}`, text: known ? "The charge is recorded with its withdrawal, and the check is saved." : "The difference is recorded with your explanation, and the check is saved.",
        accounts: seen.accounts.map((a) => ({ ...a, recorded: a.shown, gap: 0, was: a.gap })) });
    });
  };
  const leave = () => void run(async () => {
    await save(seen, { explanation, leave: true });
    setResult({ title: `${short} and the app still differ`, text: "Your explanation is saved. Nothing was changed, and the app keeps reminding you until it is settled.",
      accounts: seen.accounts });
  });
  if (result) return (
    <section ref={section} className="formCard investForm" role="status" aria-label={`Result of the check with ${short}`}>
      <h2>{result.title}</h2>
      <Compared accounts={result.accounts} short={short} />
      <p>{result.text}</p>
      <div className="actionRow"><button type="button" autoFocus onClick={() => void onDone()}>OK</button></div>
    </section>
  );
  if (!seen) return (
    <form ref={section} className="formCard investForm" onSubmit={compare} aria-label={`Check with ${short}`}>
      <h2>{surprise ? `Surprise check with ${short}` : `Check with ${short}`}</h2>
      <p className="investHint">Type each balance exactly as {short}'s app reads now.</p>
      <fieldset disabled={busy} className="loanFields">
        {accounts.map((a) => (
          <FormField key={a.id} label={`${a.name} (${businessCurrency()})`} type="number" min="0" step="0.01" required
            value={shown[a.id] ?? ""} onChange={(event) => setShown({ ...shown, [a.id]: event.target.value })} />))}
      </fieldset>
      <div className="actionRow">
        <button disabled={busy}>Compare</button>
        <button type="button" className="secondary" onClick={onCancel}>Cancel</button>
      </div>
      <FormError title="Could not check." message={error} />
    </form>
  );
  return (
    <form ref={section} className="formCard investForm" onSubmit={settle} aria-label={`Check with ${short}`}>
      <h2>{short} and the app differ</h2>
      <Compared accounts={seen.accounts} short={short} />
      {seen.accounts.filter((a) => a.recent?.length).map((a) => (
        <details key={a.investment} className="investRates">
          <summary>Recorded in {a.name} since the last check ({a.recent.length})</summary>
          <ul>{a.recent.map((m) => <li key={m.id}>{day(m.occurred_on)}: {KIND[m.kind]} {money(m.amount)}</li>)}</ul>
        </details>))}
      {seen.warning ? <p className="investWarning">{seen.warning}</p> : (
        <fieldset disabled={busy} className="loanFields">
          {seen.moves.length > 0 && <fieldset className="investWhose">
            <legend>{seen.moves.map((m) => `Did ${money(m.amount)} go into ${m.to_name} instead of ${m.from_name}?`).join(" ")}</legend>
            <label><input type="radio" name="moved" checked={moved === true} onChange={() => { setMoved(true); setAnswers({}); }} /> Yes, {short} has it there</label>
            <label><input type="radio" name="moved" checked={moved === false} onChange={() => { setMoved(false); setAnswers({}); }} /> No, they are separate</label>
          </fieldset>}
          {asked.map((a) => (
            <fieldset key={`${a.investment}-${moved}`} className="investWhose">
              <legend>{a.name}: {short} has {money(Math.abs(left[a.investment]) / 100)} {left[a.investment] < 0 ? "less" : "more"}. What was it?</legend>
              {[...(phoneCharge(a, left[a.investment], short) ? [["PHONE", phoneCharge(a, left[a.investment], short)]] : []), ...answersFor(a, left[a.investment], short)].map(([value, label]) => (
                <label key={value}><input type="radio" name={`answer-${a.investment}`} checked={answers[a.investment] === value}
                  onChange={() => setAnswers({ ...answers, [a.investment]: value })} /> {label}</label>))}
            </fieldset>))}
          <FormField label="Date it happened" type="date" max={today()} value={on} onChange={(event) => setOn(event.target.value || today())} required />
        </fieldset>
      )}
      {seen.explain && !known && <fieldset disabled={busy} className="loanFields">
        <FormField label="Explain the difference">
          <textarea value={explanation} onChange={(event) => setExplanation(event.target.value)} rows={3} minLength={15} maxLength={500} required
            placeholder="What happened to the money, when and why" />
        </FormField>
      </fieldset>}
      <div className="actionRow">
        {!seen.warning && <button disabled={busy || !ready}>Make the app match {short}</button>}
        <button type="button" className="secondary" disabled={busy} onClick={() => setSeen(null)}>Change the balances</button>
        <button type="button" className="linkButton" disabled={busy || known || !explained} onClick={leave}>Leave it for now</button>
        <button type="button" className="linkButton" onClick={onCancel}>Cancel</button>
      </div>
      <FormError title="Could not record it." message={error} />
    </form>
  );
}

// How one account stands against the fund's own app.
export function FundCheckLine({ check, short }) {
  if (!check) return null;
  const gap = cents(check.gap);
  if (!check.checked_at) return <small>not checked with {short} yet</small>;
  const when = new Date(check.checked_at).toLocaleDateString(undefined, { day: "numeric", month: "short" });
  return <small>{gap ? <b>{short} showed {money(Math.abs(check.gap))} {gap < 0 ? "less" : "more"} on {when}</b> : `same as ${short} on ${when}`}
    {check.since > 0 && ` · ${check.since} ${check.since === 1 ? "entry" : "entries"} since, not checked yet`}</small>;
}

// Accounts that do not agree with the fund's own app, or whose latest moves were not checked against it.
export function FundCheckReminder({ rows, action }) {
  if (!rows?.length) return null;
  const off = rows.filter((row) => cents(row.gap));
  const short = rows[0].fund;
  const surprise = rows.some((row) => row.surprise);
  return (
    <section className="investReminder" role="status" aria-label={`Check with ${short}`}>
      <div>
        <b>{surprise ? `Surprise check: what does ${short} show now?` : off.length ? `The app does not agree with ${short}` : `Check your balances with ${short}`}</b>
        <p>{off.length
          ? off.map((row) => `${row.name}: ${short} showed ${money(Math.abs(row.gap))} ${Number(row.gap) < 0 ? "less" : "more"}`).join("; ") + "."
          : surprise ? `Open ${short}'s app and type the balance of ${rows.map((row) => row.name).join(" and ")} as it reads.`
          : `Money was recorded in ${rows.map((row) => row.name).join(" and ")} since the last check.`}</p>
      </div>
      {action || <a className="button" href="/admin/investments">Check with {short}</a>}
    </section>
  );
}

// Every check made against the fund's own app, newest first, with the explanation given for any difference.
export function FundCheckHistory({ fund }) {
  const rows = fund?.history || [];
  if (!rows.length) return null;
  const when = (value) => new Date(value).toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit" });
  return (
    <details className="investRates">
      <summary>Checks with {fund.short} ({rows.length})</summary>
      <table className="loanRepayments stackTable">
        <thead><tr><th>When</th><th>{fund.short} showed</th><th>Result</th><th>Explanation</th></tr></thead>
        <tbody>{rows.map((c) => {
          const off = c.accounts.filter((a) => cents(a.gap));
          return (
            <tr key={c.id}>
              <td data-label="When">{when(c.checked_at)}<small> · {c.surprise ? "surprise" : "your own"}{c.checked_by && `, ${c.checked_by}`}</small></td>
              <td data-label={`${fund.short} showed`}>{c.accounts.map((a) => <div key={a.investment}>{a.name}: {money(a.shown)}</div>)}</td>
              <td data-label="Result">{off.length ? off.map((a) => <div key={a.investment}>{a.name}: {money(Math.abs(a.gap))} {Number(a.gap) < 0 ? "less" : "more"}</div>) : "Same as the app"}
                {!c.settled && <small>left to settle</small>}</td>
              <td data-label="Explanation">{c.explanation || (off.length ? "Interest" : "—")}</td>
            </tr>);
        })}</tbody>
      </table>
    </details>
  );
}
