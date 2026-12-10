// The M-Pesa commission each of the latest shifts earned, newest first; the open shift keeps counting as it runs.
// "≈" when some of it was worked out from the rates the app learned rather than read off the agent line.
export function ShiftCommission({ shifts, money, timeZone }) {
  if (!shifts?.length) return null;
  const day = (value) => new Date(value).toLocaleDateString(undefined, { timeZone, weekday: "short", day: "numeric", month: "short" });
  const clock = (value) => new Date(value).toLocaleTimeString(undefined, { timeZone, hour: "numeric", minute: "2-digit" });
  const total = shifts.reduce((sum, shift) => sum + Number(shift.earned || 0), 0);
  return <section className="dashCard shiftCommission" aria-labelledby="shift-commission-title">
    <h2 id="shift-commission-title">M-Pesa commission per shift</h2>
    <dl className="dashList">
      {shifts.map((shift) => <div key={shift.id}>
        <dt>{day(shift.opened_at)}{shift.open ? " · open now" : ` · ${clock(shift.opened_at)}–${clock(shift.closed_at)}`}
          {shifts.some((other) => other.outlet !== shift.outlet) && <small> · {shift.outlet}</small>}</dt>
        <dd>{shift.learned > 0 ? "≈ " : ""}{money(shift.earned)}
          {shift.unknown > 0 && <small className="muted"> · {shift.unknown} not worked out yet</small>}</dd>
      </div>)}
    </dl>
    <p className="muted">{money(total)} over the last {shifts.length === 1 ? "shift" : `${shifts.length} shifts`}.{" "}
      <a href="/admin/mpesa">M-Pesa page</a></p>
  </section>;
}
