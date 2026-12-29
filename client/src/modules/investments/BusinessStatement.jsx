import { useEffect, useState } from "react";
import { api } from "../../core/api/client";
import { businessCurrency } from "../../core/organization/presentation";

const money = (value) => `${Number(value) < 0 ? "− " : ""}${businessCurrency()} ${Math.abs(Number(value || 0)).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const monthName = (month) => new Date(`${String(month).slice(0, 7)}-15T12:00:00`).toLocaleDateString(undefined, { month: "long", year: "numeric" });
const day = (value) => new Date(`${value}T12:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" });

// The business's account month by month (2026-12-29, owner: "i want clear calculation every month… keep track of
// everything, like which money was withdrawn where did what"): start + what came in − where it went = end, then each
// entry. ``changed`` is the page's data: a new one means something was recorded, so it is read again.
export function BusinessStatement({ changed }) {
  const [data, setData] = useState();
  const [picked, setPicked] = useState("");
  useEffect(() => {
    let live = true;
    // The page works without this: a failed read leaves the last one shown.
    api("/api/v1/accounting/investments/business-statement/").then((found) => { if (live) setData(found); }).catch(() => {});
    return () => { live = false; };
  }, [changed]);
  if (!data?.months?.length) return null;
  const month = data.months.find((row) => row.month === picked) || data.months[0];
  const { profit } = data;
  return (
    <section className="formCard businessStatement" aria-label="The business's account month by month">
      <h2>The business&apos;s account, month by month</h2>
      <p className="muted">{data.accounts.join(", ")}: {money(data.balance)} now.</p>
      <p className="profitWhere">Profit made since the start <b>{money(profit.made)}</b> · still held as money in the business
        {" "}<b>{money(Math.max(Number(profit.held), 0))}</b> · the business&apos;s money that has gone to you <b>{money(profit.to_you)}</b>
        {Number(profit.own_put_in) > 0 && <> · your own money put in <b>{money(profit.own_put_in)}</b></>}</p>
      <label>Month
        <select value={month.month} onChange={(event) => setPicked(event.target.value)}>
          {data.months.map((row) => <option key={row.month} value={row.month}>{monthName(row.month)}</option>)}
        </select>
      </label>
      <dl className="statementSums">
        <div><dt>In the account at the start</dt><dd>{money(month.opening)}</dd></div>
        {month.came.map((row) => <div key={row.label}><dt>+ {row.label}</dt><dd>{money(row.amount)}</dd></div>)}
        {month.went.map((row) => <div key={row.label}><dt>− {row.label}</dt><dd>{money(row.amount)}</dd></div>)}
        <div className="statementEnd"><dt>In the account at the end</dt><dd>{money(month.closing)}</dd></div>
      </dl>
      <p>Profit made in {monthName(month.month)}: <b>{money(month.profit)}</b>. The business&apos;s money that went to you: <b>{money(month.to_you)}</b>.</p>
      {Number(month.unexplained) > 0.004 && <p className="investWarning" role="status">{money(month.unexplained)} taken out this month is not
        accounted for yet. Record what it paid: under Expenses, or Receive stock.</p>}
      {month.lines.length ? <ul className="statementLines">
        {month.lines.map((line) => <li key={line.id}>
          <div><b>{day(line.on)} · {line.label}</b><b>{Number(line.amount) > 0 ? "+ " : ""}{money(line.amount)}</b></div>
          {line.detail && <small>{line.detail}</small>}
          <small>Left in the business&apos;s account: {money(line.balance)}</small>
        </li>)}
      </ul> : <p className="muted">Nothing moved in or out this month.</p>}
    </section>
  );
}
