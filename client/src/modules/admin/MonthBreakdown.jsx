import { Fragment, useEffect, useRef, useState } from "react";
import { api } from "../../core/api/client";
import { profitText } from "./plainMoney";

// One month's profit, record by record (owner 2026-12-06: "tell me this was sold at this and gained this amount of
// profit, this service was done and earned this amount, this investment attained this amount of interest, M-Pesa
// attained this amount of commission, M-KOPA too"). First the sum (each kind with + or −, = the profit), then every
// item sold with its price, cost and profit (each sale under it), and every commission payment, interest, running cost
// and the rest, one line each. The lines are the profit card's own records, so they always add up to its figure.
const monthName = (day) => new Date(`${day}T12:00:00`).toLocaleDateString(undefined, { month: "long", year: "numeric" });
const dayName = (day) => new Date(`${day}T12:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" });
const count = (value) => { const n = Number(value); return Number.isInteger(n) ? String(n) : String(+n.toFixed(3)); };

function Signed({ value, money }) {
  const n = Number(value);
  return <b className={n < 0 ? "loss" : n > 0 ? "profitGreenMonth" : ""}>{n < 0 ? `− ${money(-n)}` : `+ ${money(n)}`}</b>;
}

function Items({ section, money }) {
  const [open, setOpen] = useState(null);
  const service = section.key === "services";
  return <table className="monthItems">
    <thead><tr><th scope="col">{service ? "Service" : "Item"}</th><th scope="col">How many</th><th scope="col">{service ? "Charged" : "Sold for"}</th>
      <th scope="col">{service ? "Used up" : "Cost to buy"}</th><th scope="col">{service ? "Earned" : "Profit"}</th></tr></thead>
    <tbody>{section.items.map((item, at) => <Fragment key={at}>
      <tr>
        <th scope="row">{item.sales.length ? <button type="button" className="linkButton" aria-expanded={open === at}
          onClick={() => setOpen(open === at ? null : at)}>{item.name}</button> : item.name}</th>
        <td>{item.quantity == null ? "" : count(item.quantity)}</td>
        <td>{money(item.sold_for)}</td><td>{money(item.cost)}</td><td><Signed value={item.profit} money={money} /></td>
      </tr>
      {open === at && item.sales.map((sale, n) => <tr key={n} className="monthSale">
        <td>{dayName(sale.date)} · {sale.sale}</td>
        <td>{count(sale.quantity)} × {money(sale.price)}</td>
        <td>{money(sale.sold_for)}</td><td>{money(sale.cost)}</td><td><Signed value={sale.profit} money={money} /></td>
      </tr>)}
    </Fragment>)}</tbody>
    <tfoot><tr><th scope="row">All {service ? "services" : "goods"}</th><td /><td>{money(section.sold_for)}</td><td>{money(section.cost)}</td>
      <td><Signed value={section.total} money={money} /></td></tr></tfoot>
  </table>;
}

function Lines({ section, money }) {
  return <ul className="monthLines">{section.lines.map((line, at) => <li key={at}>
    <span className="monthLineDate">{dayName(line.date)}</span>
    <span>{line.about}{line.part && section.key === "expenses" ? <small> ({line.part})</small> : null}
      {line.phones?.length > 0 && <small className="monthPhones">{line.phones.map((phone) =>
        `${phone.phone} for ${phone.customer}${phone.amount != null ? `: ${money(phone.amount)}` : ""}`).join(" · ")}</small>}</span>
    <Signed value={line.amount} money={money} />
  </li>)}</ul>;
}

export function MonthBreakdown({ month, money, onClose }) {
  const [found, setFound] = useState(null);
  const [error, setError] = useState("");
  const here = useRef(null);
  useEffect(() => {
    let live = true;
    setFound(null); setError("");
    api(`/api/v1/inventory/dashboard/month/?month=${month.slice(0, 7)}`)
      .then((answer) => { if (live) setFound(answer); })
      .catch((problem) => { if (live) setError(problem?.message || "Could not load the month."); });
    here.current?.scrollIntoView?.({ behavior: "smooth", block: "start" });
    return () => { live = false; };
  }, [month]);
  return <section className="monthBreakdown" ref={here} aria-labelledby="month-breakdown-title">
    <div className="monthBreakdownHead">
      <h3 id="month-breakdown-title">What made {monthName(month)}'s profit</h3>
      <button type="button" className="secondary" onClick={onClose}>Close</button>
    </div>
    {error && <p className="loss">{error}</p>}
    {!found && !error && <p className="muted">Loading every sale, service and payment of the month…</p>}
    {found && <>
      {found.sections.length === 0 && <p>Nothing was recorded in {monthName(month)}.</p>}
      {found.sections.length > 0 && <ol className="monthSum">
        {found.sections.map((section) => <li key={section.key}><a href={`#month-${section.key}`}>{section.title}</a> <Signed value={section.total} money={money} /></li>)}
        <li className="monthSumTotal">Profit for {monthName(month)} <strong className={Number(found.profit) < 0 ? "loss" : "profitGreenMonth"}>= {profitText(found.profit, money)}</strong></li>
      </ol>}
      {found.sections.map((section) => <div key={section.key} id={`month-${section.key}`} className="monthSection">
        <h4>{section.title} <Signed value={section.total} money={money} /></h4>
        <p className="muted">{section.note}{section.items?.some((item) => item.sales.length) ? " Tap a name to see each sale." : ""}</p>
        {section.items ? <Items section={section} money={money} /> : <Lines section={section} money={money} />}
      </div>)}
    </>}
  </section>;
}
