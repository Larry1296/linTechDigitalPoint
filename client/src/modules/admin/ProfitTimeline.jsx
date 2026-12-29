import { Fragment, useState } from "react";
import { MonthBreakdown } from "./MonthBreakdown";
import { profitText } from "./plainMoney";

// The business's performance on one card (owner 2026-12-02). The headline is this month's profit; until this month
// has made some, it is last month's. Under it are the profit added up since the start with each part's share, this
// month's daily average and where the month ends at that pace, today against the opening hours (9 am to 10 pm) with
// the hours left and where today ends at its pace, and every month with its profit and the running total.
const clock = (hour) => {
  const h = Math.floor(hour) % 24;
  const minutes = Math.round((hour - Math.floor(hour)) * 60);
  const suffix = h < 12 ? "am" : "pm";
  return `${h % 12 || 12}${minutes ? `:${String(minutes).padStart(2, "0")}` : ""} ${suffix}`;
};
const hours = (value) => {
  const whole = Math.floor(value);
  const minutes = Math.round((value - whole) * 60);
  if (minutes === 60) return `${whole + 1} h`;
  return whole && minutes ? `${whole} h ${minutes} min` : whole ? `${whole} h` : `${minutes} min`;
};
const monthOf = (day) => new Date(`${day}T12:00:00`).toLocaleDateString(undefined, { month: "long", year: "numeric" });
const shortMonth = (day) => new Date(`${day}T12:00:00`).toLocaleDateString(undefined, { month: "short", year: "numeric" });

// Running costs paid today (rent, electricity tokens) are one-off payments, already taken out of the business's money:
// the headline and the pace are what today's selling earned, and the costs follow on their own line with the result
// after them (owner 2026-12-04: a 200 electricity payment showed as "151 loss so far" and a loss pace for the day).
function Today({ today, pace, money, mpesa }) {
  if (!pace || today?.profit == null) return null;
  const costs = Number(today.expenses || 0);
  const after = Number(today.profit);
  const made = after + costs;
  const rate = pace.hours_open > 0 ? made / pace.hours_open : null;
  const atClose = rate != null ? made + rate * pace.hours_left : null;
  return <div className="profitToday">
    <h3>Today</h3>
    <p className="profitTodayFigure"><strong className={Number(made) < 0 ? "loss" : "profitGreenToday"}>{profitText(made, money)}</strong> from selling so far</p>
    {costs > 0 && <p>Running costs paid today: <b>{money(costs)}</b>, already taken out of the business's money. After them, today stands
      at <b>{profitText(after, money)}</b>; the sales of the coming days cover them.</p>}
    {pace.state === "before" && <p>Opens at {clock(pace.opens)}, {hours(pace.hours_total)} open until {clock(pace.closes)}.</p>}
    {pace.state === "open" && <>
      <p>Open since {clock(pace.opens)}: <b>{hours(pace.hours_open)}</b> so far, <b>{hours(pace.hours_left)} left</b> until {clock(pace.closes)}.</p>
      <div className="profitDayBar" role="img" aria-label={`${Math.round(100 * pace.hours_open / pace.hours_total)}% of today's opening hours gone`}>
        <span style={{ width: `${Math.min(100, 100 * pace.hours_open / pace.hours_total)}%` }} /></div>
      {rate != null && made !== 0 && <p>About <b>{money(rate)}</b> an hour. At this pace, about <b>{profitText(atClose, money)}</b> by closing.</p>}
    </>}
    {pace.state === "closed" && <p>Closed at {clock(pace.closes)}. Today made {profitText(made, money)} in {hours(pace.hours_total)}{made ? `, about ${money(made / pace.hours_total)} an hour` : ""}.</p>}
    {mpesa && <p className="muted">M-Pesa commission is added at the end of the month, when Safaricom pays it.</p>}
  </div>;
}

export function ProfitTimeline({ owner, units, businessDate, investing, money, mpesa, monthParts }) {
  // The month opened record by record (MonthBreakdown), from the headline or a row of the month-by-month table.
  const [opened, setOpened] = useState(null);
  const ever = owner?.all_time;
  if (ever?.profit == null) return null;
  const thisMonth = owner.this_month;
  const lastMonth = owner.last_month;
  const months = owner.months || [];
  const current = thisMonth?.profit != null && Number(thisMonth.profit) > 0;
  const head = current ? thisMonth : lastMonth?.profit != null ? lastMonth : thisMonth;
  const headIsLast = head === lastMonth && head !== thisMonth;
  // This month's pace: profit so far over the days gone, and the month at that pace.
  const day = businessDate ? Number(businessDate.slice(8, 10)) : null;
  const length = thisMonth?.month ? new Date(Number(thisMonth.month.slice(0, 4)), Number(thisMonth.month.slice(5, 7)), 0).getDate() : null;
  const perDay = current && day ? Number(thisMonth.profit) / day : null;
  const biggest = Math.max(1, ...months.map((row) => Math.abs(Number(row.profit))));
  const parts = units.filter((unit) => !unit.restricted && unit.all_time?.profit != null);
  return <section className="dashCard profitTimeline" aria-labelledby="profit-timeline-title">
    <h2 id="profit-timeline-title">Profit and how the business is doing</h2>
    <div className="profitHead">
      <div>
        <span>{headIsLast ? `Last month, ${monthOf(head.month)}` : `This month, ${monthOf(head.month)} so far`}</span>
        <strong className={Number(head.profit) < 0 ? "loss" : "profitGreenMonth"}>{profitText(head.profit, money)}</strong>
        {headIsLast && thisMonth?.month && <small>{monthOf(thisMonth.month)} has no profit yet{thisMonth.profit != null && Number(thisMonth.profit) < 0 ? ` (${profitText(thisMonth.profit, money)} so far)` : ""}, so last month's is shown until it does.</small>}
        {headIsLast && !lastMonth.complete && <small>Still waiting for its M-Pesa commission, paid by the 5th.</small>}
        {monthParts && monthParts(head) && <small>{monthParts(head)}</small>}
        <button type="button" className="linkButton profitWhy" onClick={() => setOpened(head.month)}>See each sale, service and payment behind it</button>
      </div>
      <div>
        <span>Profit added up since the start{owner.since ? `, ${new Date(`${owner.since}T12:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}` : ""}</span>
        <strong className={Number(ever.profit) < 0 ? "loss" : "profitGreenEver"}>{profitText(ever.profit, money)}</strong>
        {/* Each part's profit since the start in the same green as the figure above (red at a loss). */}
        <small>{[...parts.map((unit) => <>{unit.name} <b className={Number(unit.all_time.profit) < 0 ? "loss" : "profitGreenEver"}>{profitText(unit.all_time.profit, money)}</b></>),
          (investing || Number(ever.interest || 0)) && <>interest on investments <b className={Number(ever.interest || 0) < 0 ? "loss" : "profitGreenEver"}>{money(ever.interest || 0)}</b></>,
          Number(ever.owed_profit || 0) > 0 && `${money(ever.owed_profit)} more when customers pay`].filter(Boolean)
          .map((part, at) => <Fragment key={at}>{at ? " · " : ""}{part}</Fragment>)}</small>
      </div>
    </div>
    {owner.profit_where && <p className="profitWhere">Of the <b>{profitText(owner.profit_where.made, money)}</b> profit made,
      {" "}<b>{money(Math.max(Number(owner.profit_where.held), 0))}</b> is still held as money in the business, and <b>{money(owner.profit_where.to_you)}</b> of
      the business&apos;s money has gone to you. <a href="/admin/investments">See where it went, month by month</a></p>}
    <dl className="profitStats">
      {current && lastMonth?.profit != null && <div><dt>Last month, {monthOf(lastMonth.month)}</dt><dd>{profitText(lastMonth.profit, money)}{!lastMonth.complete ? " so far" : ""}</dd></div>}
      {perDay != null && <div><dt>A day this month, on average</dt><dd>{money(perDay)}</dd></div>}
      {perDay != null && length && <div><dt>At this pace, {monthOf(thisMonth.month)} ends at about</dt><dd>{profitText(perDay * length, money)}</dd></div>}
      {months.length > 1 && <div><dt>A month on average</dt><dd>{profitText(Number(ever.profit) / months.length, money)}</dd></div>}
    </dl>
    <Today today={owner.today} pace={owner.pace} money={money} mpesa={mpesa} />
    {months.length > 0 && <div className="profitMonths">
      <h3>Month by month</h3>
      <p className="muted">Tap a month to see what made its profit, sale by sale.</p>
      <table>
        <thead><tr><th scope="col">Month</th><th scope="col">Profit</th><th scope="col">Added up</th></tr></thead>
        <tbody>{months.map((row) => {
          const value = Number(row.profit);
          return <tr key={row.month}>
            <th scope="row"><button type="button" className="linkButton" aria-expanded={opened === row.month}
              onClick={() => setOpened(opened === row.month ? null : row.month)}>{shortMonth(row.month)}{row.month === thisMonth?.month ? " (so far)" : ""}</button></th>
            <td><span className="profitMonthBar"><span className={value < 0 ? "loss" : ""} style={{ width: `${100 * Math.abs(value) / biggest}%` }} /></span>
              <span className={value < 0 ? "loss" : "profitGreenMonth"}>{profitText(value, money)}</span></td>
            <td className={Number(row.total) < 0 ? "loss" : "profitGreenEver"}>{profitText(row.total, money)}</td>
          </tr>;
        })}</tbody>
      </table>
    </div>}
    {opened && <MonthBreakdown month={opened} money={money} onClose={() => setOpened(null)} />}
    <a className="profitMore" href="/admin/reports">Full reports</a>
  </section>;
}
