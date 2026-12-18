import { useState } from "react";
import { FormError } from "../../components/forms/FormNotice";
import { businessCurrency, businessTimeZone } from "../../core/organization/presentation";
import { CashCounter, NOTES, countFrom, countPayload, countTotal, emptyCount } from "./CashCounter";

// The notes and coins in the agency's drawer, always on the screen while the shift is open. They follow each
// transaction: only the notes that came in or went out are entered, and they must add up to what was recorded.

const round = (value) => Math.round(Number(value || 0) * 100) / 100;
const money = (value) => `${businessCurrency()} ${Math.abs(round(value)).toLocaleString()}`;
const clock = (value) => new Date(value).toLocaleTimeString([], { timeZone: businessTimeZone(), hour: "2-digit", minute: "2-digit" });
const KINDS = { CUSTOMER_DEPOSIT: "deposit", CUSTOMER_WITHDRAWAL: "withdrawal", AIRTIME_SALE: "airtime sale", FLOAT_TOPUP: "float top-up",
  CASH_REBALANCE: "cash brought in", PART_RETURN: "money returned", EXPENSE: "cost paid", COMMISSION: "commission paid in cash",
  INVESTMENT: "money moved to or from an investment", REVERSAL: "correction" };
const kind = (type) => KINDS[type] || "transaction";

// The count to start a full count from: the running one, so only what differs is changed.
export const runningCount = (drawer) => (drawer?.count ? countFrom(drawer.count, drawer.total) : emptyCount());

export function RunningCountNote({ drawer }) {
  if (!drawer?.count) return null;
  const waiting = drawer.pending.length;
  return <p className="formNotice" role="note">Filled in from your running count. Look at each pile in the drawer and change only what is different.
    {waiting > 0 && ` The notes of ${waiting} ${waiting === 1 ? "transaction are" : "transactions are"} not in it yet.`}</p>;
}

export function NotesStrip({ drawer, onCount, onEnter }) {
  if (!drawer.count) return (
    <section className="notesStrip" aria-label="Notes and coins in the drawer">
      <p className="notesStatus"><span>This shift opened without its notes. Count the drawer once and it is kept up from there.</span>
        <button type="button" onClick={onCount}>Count the drawer</button></p>
    </section>
  );
  const difference = round(drawer.difference);
  const waiting = drawer.pending.length;
  return (
    <section className={`notesStrip${difference ? " off" : ""}`} aria-label="Notes and coins in the drawer">
      <dl>
        {NOTES.map((note) => <div key={note}><dt>{note.toLocaleString()}</dt><dd>{Number(drawer.count[note] || 0).toLocaleString()}</dd></div>)}
        <div><dt>Coins</dt><dd>{round(drawer.count.coins).toLocaleString()}</dd></div>
      </dl>
      <div className="notesStatus">
        <span role="status"><strong>{money(drawer.total)}</strong>{" "}
          {difference ? <b className="notesOff">{money(difference)} {difference > 0 ? "more" : "less"} than the records</b>
            : waiting ? "" : <span className="notesOk">✓ matches the records</span>}
          {waiting > 0 && <b className="notesWaiting"> {waiting} {waiting === 1 ? "transaction" : "transactions"} to enter</b>}</span>
        <span className="notesActions">
          {waiting > 0 && <button type="button" onClick={onEnter}>Enter notes</button>}
          <button type="button" className="secondary" onClick={onCount}>Update count</button>
        </span>
      </div>
      {difference !== 0 && drawer.differences.length > 0 && <p className="notesWhere">
        {drawer.differences.slice(-3).map((row) => `${clock(row.at)} ${row.many > 1 ? `${row.many} transactions` : kind(row.type)}: ${money(row.entered)} entered, ${money(row.expected)} recorded`).join(" · ")}</p>}
    </section>
  );
}

// What the waiting transactions brought in and took out, together.
const sumOf = (items) => items.reduce((sum, item) => {
  const cash = Number(item.cash);
  return cash > 0 ? { ...sum, in: round(sum.in + cash) } : { ...sum, out: round(sum.out - cash) };
}, { in: 0, out: 0 });
const inAndOut = ({ in: came, out: went }) => [came > 0 && `${money(came)} in`, went > 0 && `${money(went)} out`].filter(Boolean).join(" and ");

// Never in the way of the next customer: the notes are entered when the person is ready, for all of them at once.
export function WaitingNotes({ waiting, onEnter }) {
  return <p className="formNotice notesReminder" role="status">
    <span>{waiting.length} {waiting.length === 1 ? "transaction" : "transactions"} without notes yet: <strong>{inAndOut(sumOf(waiting))}</strong>. Carry on, and enter the notes together when you are ready.</span>
    <button type="button" className="secondary" onClick={onEnter}>Enter notes</button>
  </p>;
}

// One denomination: − and + for a quick tap, or the number typed.
function NoteRow({ note, value, onChange, words }) {
  const pieces = Number.parseInt(value, 10) || 0;
  return (
    <div className="noteRow">
      <span>{note.toLocaleString()}</span>
      <button type="button" className="secondary" aria-label={`One ${note} note less ${words}`} disabled={!pieces} onClick={() => onChange(pieces > 1 ? String(pieces - 1) : "")}>−</button>
      <input type="number" inputMode="numeric" min="0" step="1" placeholder="0" aria-label={`${note} notes ${words}`} value={value} onChange={(event) => onChange(event.target.value)} />
      <button type="button" className="secondary" aria-label={`One ${note} note more ${words}`} onClick={() => onChange(String(pieces + 1))}>+</button>
    </div>
  );
}

function NotesSide({ legend, words, count, onChange }) {
  const set = (key, value) => onChange({ ...count, [key]: value });
  return (
    <fieldset className="noteSide">
      <legend>{legend}</legend>
      {NOTES.map((note) => <NoteRow key={note} note={note} words={words} value={count[note]} onChange={(value) => set(note, value)} />)}
      <label className="noteRow noteCoins"><span>Coins</span>
        <input type="number" inputMode="decimal" min="0" step="0.01" placeholder="Total, e.g. 30" aria-label={`Coins ${words}`} value={count.coins}
          onChange={(event) => set("coins", event.target.value)} /></label>
    </fieldset>
  );
}

// The notes of everything that moved cash since the last time, as one set: ten deposits, then the notes they added.
// Any of them can be left out for later. Change given back, or what went out meanwhile, is the other side.
export function NotesForm({ items, employee = false, onSave, onLater, onCount }) {
  const [leftOut, setLeftOut] = useState([]);
  const [main, setMain] = useState(emptyCount);
  const [change, setChange] = useState(emptyCount);
  const [gaveChange, setGaveChange] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const key = (item) => item.ids.join("-");
  const chosen = items.filter((item) => !leftOut.includes(key(item)));
  const sums = sumOf(chosen);
  const both = sums.in > 0 && sums.out > 0; // deposits and withdrawals together
  const cameIn = both || !sums.out;
  const withChange = both || gaveChange;
  const due = cameIn ? round(sums.in - sums.out) : sums.out;
  const entered = round(countTotal(main) - (withChange ? countTotal(change) : 0));
  const left = round(due - entered);
  const started = countTotal(main) > 0 || (withChange && countTotal(change) > 0);
  const save = async (accept) => {
    if (busy) return;
    const given = countPayload(main), back = countPayload(withChange ? change : emptyCount());
    const sign = cameIn ? 1 : -1;
    setBusy(true);
    setError("");
    try {
      await onSave({ transactions: chosen.flatMap((item) => item.ids), accept_difference: accept,
        changes: Object.fromEntries(Object.keys(given).map((key) => [key, key === "coins" ? String(round(sign * (given[key] - back[key]))) : sign * (given[key] - back[key])])) });
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };
  const one = chosen.length === 1 ? chosen[0] : null;
  const name = one ? kind(one.type) : `${chosen.length} transactions`;
  const tick = (item) => setLeftOut((all) => (all.includes(key(item)) ? all.filter((each) => each !== key(item)) : [...all, key(item)]));
  return (
    <form className="formCard notesForm" aria-label="Notes of the transactions" onSubmit={(event) => { event.preventDefault(); if (!left && chosen.length) void save(false); }}>
      <h2>{both ? "Which notes came in and went out?" : cameIn ? "Which notes came in?" : "Which notes went out?"}</h2>
      {items.length === 1 ? <p>{clock(one?.occurred_at ?? items[0].occurred_at)} {name}: <strong>{money(due)}</strong> {cameIn ? "into" : "out of"} the drawer
        {one?.type === "FLOAT_TOPUP" && one.ids.length > 1 && ", with its transaction cost"}.</p>
        : <>
          <p>{name}: <strong>{inAndOut(sums) || money(0)}</strong>. Enter only the notes they {both ? "brought in and took out" : cameIn ? "added" : "took out"}, all together.</p>
          <details className="noteItems"><summary>See them, or leave some for later</summary>
            <ul>{items.map((item) => <li key={key(item)}><label className="noteChange">
              <input type="checkbox" checked={!leftOut.includes(key(item))} disabled={busy} onChange={() => tick(item)} />
              {clock(item.occurred_at)} {kind(item.type)}: {money(item.cash)} {Number(item.cash) > 0 ? "in" : "out"}</label></li>)}</ul></details>
        </>}
      <fieldset disabled={busy} className="noteFields">
        <div className="noteSides">
          <NotesSide legend={cameIn ? "Came in" : "Went out"} words={cameIn ? "in" : "out"} count={main} onChange={setMain} />
          {withChange && <NotesSide legend={both ? "Went out" : cameIn ? "Change you gave back" : "Change you got back"} words={both ? "out" : cameIn ? "given back" : "got back"} count={change} onChange={setChange} />}
        </div>
        {!both && <label className="noteChange"><input type="checkbox" checked={gaveChange} onChange={(event) => { setGaveChange(event.target.checked); if (!event.target.checked) setChange(emptyCount()); }} />
          {cameIn ? "I gave change back" : "I got change back"}</label>}
        <p className={`noteSum ${left ? "notesOff" : "notesOk"}`} role="status">{left === 0 ? `✓ Adds up to the ${name}: ${both ? inAndOut(sums) : money(due)}`
          : both ? `${money(left)} ${left > 0 ? "less" : "more"} than the ${name} should leave in the drawer`
          : left > 0 ? `${money(entered)} entered, ${money(left)} still to enter` : `${money(left)} more than the ${name}`}</p>
        <div className="actionRow">
          <button disabled={left !== 0 || !chosen.length}>Save notes</button>
          {started && left !== 0 && chosen.length > 0 && <button type="button" className="secondary" onClick={() => void save(true)}>
            Save anyway, {money(left)} {left > 0 === cameIn ? "short" : "over"}</button>}
          <button type="button" className="secondary" onClick={onLater}>Later</button>
          {!employee && items.length > 1 && <button type="button" className="secondary" onClick={onCount}>Count the whole drawer instead</button>}
        </div>
        {started && left !== 0 && <p className="muted">If {one ? `the ${name} itself` : "one of them"} was typed wrong, press Later and use Correct on it.</p>}
      </fieldset>
      <FormError title="Could not save the notes." message={error} />
    </form>
  );
}

// The whole drawer: starts from the running count, and replaces it.
export function CountDrawerForm({ drawer, onSave, onCancel }) {
  const [count, setCount] = useState(() => runningCount(drawer));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const total = countTotal(count);
  const difference = drawer.count ? round(total - Number(drawer.expected)) : null;
  const submit = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await onSave({ cash_count: countPayload(count) });
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };
  return (
    <form className="formCard shiftForm" aria-label="Count the drawer" onSubmit={(event) => void submit(event)}>
      <h2>Update the notes and coins</h2>
      <RunningCountNote drawer={drawer} />
      <fieldset disabled={busy}>
        <CashCounter count={count} onChange={setCount} legend="In the agency's drawer now" />
        {difference !== null && <p className={`noteSum ${difference ? "notesOff" : "notesOk"}`} role="status">{difference
          ? `${money(difference)} ${difference > 0 ? "more" : "less"} than the records (${money(drawer.expected)}). Look for a transaction not recorded, or recorded wrong.`
          : `✓ Matches the records: ${money(drawer.expected)}`}</p>}
        <div className="actionRow">
          <button>Save this count</button>
          <button type="button" className="secondary" onClick={onCancel}>Cancel</button>
        </div>
      </fieldset>
      <FormError title="Could not save the count." message={error} />
    </form>
  );
}
