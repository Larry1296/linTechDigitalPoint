import { useEffect, useState } from "react";
import { api } from "../../core/api/client";
import { useAuth } from "../../core/auth/AuthContext";
import { businessCurrency } from "../../core/organization/presentation";
import { FundCheckReminder } from "./FundCheck";

// On the dashboard: a nudge when an investment's monthly rate (and statement balance) has not been recorded this month,
// and one when M-Pesa commission is sitting in the agency's float or drawer, not invested yet.
export function InvestmentReminder() {
  const { user } = useAuth();
  const allowed = Boolean(user?.permissions?.includes("accounting.view_investment") && user?.organization?.enabled_modules?.includes("investments"));
  const [reminder, setReminder] = useState(null);
  useEffect(() => {
    if (!allowed) return undefined;
    let live = true;
    api("/api/v1/accounting/investments/reminder/").then((data) => { if (live) setReminder(data); }).catch(() => {});
    return () => { live = false; };
  }, [allowed]);
  const due = reminder?.due || [];
  const commission = reminder?.commission || [];
  const checks = reminder?.fund_checks || [];
  if (!due.length && !commission.length && !checks.length) return null;
  const names = due.map((i) => i.name).join(" and ");
  return (
    <>
      <FundCheckReminder rows={checks.filter((row) => row.fund === checks[0].fund)} />
      {commission.length > 0 && <CommissionReminder rows={commission} />}
      {due.length > 0 && <section className="investReminder" role="status" aria-label="Investment check due">
        <div>
          <b>Monthly investment check due for {reminder.month}</b>
          <p>Record the rate {names} {due.length > 1 ? "pay" : "pays"} now, and the balance on the statement, so interest is recorded.</p>
        </div>
        <a className="button" href="/admin/investments">Go to investments</a>
      </section>}
    </>
  );
}

const shillings = (value) => `${businessCurrency()} ${Number(value || 0).toLocaleString()}`;

// Commission Safaricom paid into the agency and left in its float or drawer: profit waiting to be invested.
export function CommissionReminder({ rows, action }) {
  const total = rows.reduce((sum, row) => sum + Number(row.amount || 0), 0);
  const where = rows.length === 1 ? rows[0].label : `${rows.length} M-Pesa outlets`;
  const closed = rows.some((row) => !row.shift);
  return (
    <section className="investReminder" role="status" aria-label="M-Pesa commission not invested">
      <div>
        <b>{shillings(total)} M-Pesa commission not invested yet</b>
        <p>It is in {where}'s float or drawer. Invest it with what was sold: it comes out of the agency and goes into the business's account.
          {closed ? " Open today's M-Pesa shift first: it comes out through the shift." : ""}</p>
      </div>
      {action || <a className="button" href="/admin/investments">Invest it</a>}
    </section>
  );
}
