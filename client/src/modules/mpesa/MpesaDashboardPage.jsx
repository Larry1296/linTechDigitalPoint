import { Paged } from "../../components/Pager";
import { businessCurrency } from "../../core/organization/presentation";
import { FormField } from "../../components/forms/FormField";
import { FormError } from "../../components/forms/FormNotice";
import { MetricCard } from "../../components/dashboard/MetricCard";
import { useEffect, useRef, useState } from "react";
import { Empty, ErrorState, Loading } from "../../components/States";
import { useAuth } from "../../core/auth/AuthContext";
import {
  createMpesaOutlet,
  deleteMpesaOutlet,
  updateMpesaOutlet,
  getMpesaDashboard,
  getMpesaOutlets,
  getMpesaTransactions,
  openMpesaSession,
  postMpesaTransaction,
  reconcileMpesaSession,
  recordMpesaCommissionBalance,
  recordMpesaMoneyCheck,
  saveMpesaNotes,
  reverseMpesaTransaction,
} from "./api";
import { MpesaDepositForm } from "./MpesaDepositForm";
import { CustomerTransactionList } from "./CustomerTransactionList";
import { earnedLabel } from "./commissionBalance";
import { CorrectTransaction } from "./CorrectTransaction";
import { MonthlyReport } from "./MonthlyReport";
import { PastShifts } from "./PastShifts";
import { ShiftChart } from "./ShiftChart";
import { MpesaAnalysis } from "./MpesaAnalysis";
import { MpesaWithdrawalForm } from "./MpesaWithdrawalForm";
import { MpesaAirtimeForm } from "./MpesaAirtimeForm";
import { askForm, confirmAction, showError } from "../../core/ui/alerts";
import { useNewBusinessDay } from "./businessDay";
import { PartBooks } from "../admin/PartBooks";
import { CashCounter, countFrom, countPayload, countTotal, emptyCount } from "./CashCounter";
import { CountDrawerForm, NotesForm, NotesStrip, RunningCountNote, WaitingNotes, runningCount } from "./DrawerNotes";
import { OpeningCheck, emptyOpening, openingGaps } from "./OpeningCheck";
import { useLiveRefresh } from "../../core/data/liveRefresh";
import { sourceChoices, USUAL_TOPUP_COST } from "./topUp";
import { MoneyCheckForm, MoneyChecks, shiftState, when } from "./MoneyCheck";

const figure = (value) => Number(value || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
// Money in shows as +, money out as −, no change as —.
const signedFigure = (value) => (Number(value) > 0 ? `+${figure(value)}` : Number(value) < 0 ? `−${figure(-Number(value))}` : "—");
const amount = (value) => `${businessCurrency()} ${Number(value || 0).toLocaleString()}`;

// How the commission balance was reached since the last reading: commission the app worked out, less what was paid out.
function commissionSince(money) {
  const added = Number(money.commission_worked_out) > 0;
  const paid = Number(money.commission_paid_out) > 0;
  const unknown = Number(money.commission_unknown) || 0;
  if (money.commission_read == null || (!added && !paid && !unknown)) return "";
  const parts = [`Last read ${amount(money.commission_read)}`];
  if (added) parts.push(`+ ${amount(money.commission_worked_out)} worked out since`);
  if (paid) parts.push(`− ${amount(money.commission_paid_out)} paid out or used`);
  if (unknown) parts.push(`${unknown} transaction${unknown === 1 ? "" : "s"} not worked out yet`);
  return parts.join(" · ");
}

// The outlet's name and the numbers M-Pesa gave it; used both to add and to edit.
function OutletForm({ outlet, onSave, onCancel }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submit = async (event) => {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      await onSave({ display_name: values.get("display_name"), agent_reference: values.get("agent_reference"), store_number: values.get("store_number") });
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };
  return (
    <form className="formCard shiftForm" onSubmit={(event) => void submit(event)}>
      <h3>{outlet ? `Edit ${outlet.display_name}` : "Add an M-Pesa outlet"}</h3>
      {!outlet && <p>An outlet is the M-Pesa agent till you serve customers from.</p>}
      <fieldset disabled={busy}>
        <FormField label="Outlet name" name="display_name" required maxLength={160} defaultValue={outlet?.display_name} />
        <FormField label="Agent number" name="agent_reference" maxLength={80} defaultValue={outlet?.agent_reference} />
        <FormField label="Store number" name="store_number" maxLength={80} defaultValue={outlet?.store_number} />
        <div className="actionRow">
          <button>Save outlet</button>
          <button type="button" className="secondary" onClick={onCancel}>Cancel</button>
        </div>
      </fieldset>
      <FormError title="Could not save the outlet." message={error} />
    </form>
  );
}

// Every outlet with its numbers and the money in operation last recorded. A shift runs the day, so while today's is
// open the figures are live; with none open (or yesterday's still open), each working day (not Sunday) shows in red as due.
function OutletCards({ outlets, canChange, canDelete, canRead, onChanged, employee = false }) {
  const [editing, setEditing] = useState(null);
  const [error, setError] = useState("");
  const run = async (action) => {
    setError("");
    try {
      await action();
      await onChanged();
    } catch (err) {
      setError(err.message);
    }
  };
  const toggle = (outlet) => run(async () => {
    if (!(await confirmAction({ title: `${outlet.active ? "Deactivate" : "Reactivate"} ${outlet.display_name}?`,
      text: outlet.active ? "No new shifts can be opened on it. Its history is kept." : "Shifts can be opened on it again.",
      confirmButtonText: outlet.active ? "Deactivate" : "Reactivate" }))) return;
    await updateMpesaOutlet(outlet.id, { active: !outlet.active });
  });
  const remove = (outlet) => run(async () => {
    if (!(await confirmAction({ title: `Delete ${outlet.display_name}?`, text: "Only an outlet that has never had a shift can be deleted.",
      confirmButtonText: "Delete outlet" }))) return;
    await deleteMpesaOutlet(outlet.id);
  });
  // A reading taken while the shift is open (say it opened before the app asked for one): the next transaction is measured from it.
  const readCommission = (outlet) => run(async () => {
    const current = outlet.money_in_operation.commission_balance;
    const values = await askForm({ title: `Commission balance on ${outlet.display_name}`,
      text: "Read the commission balance off the agent line now. The next transaction's commission is measured from it.",
      confirmButtonText: "Record balance",
      fields: [{ name: "balance", label: "Commission balance now", required: true, placeholder: "e.g. 1250.50", value: current == null ? "" : String(Number(current)) }] });
    if (!values) return;
    await recordMpesaCommissionBalance(outlet.money_in_operation.open_session, values.balance);
  });
  if (!outlets.length) return null;
  return (
    <>
      <FormError title="Could not change the outlet." message={error} />
      <ul className="outletCards">
        {outlets.map((outlet) => {
          const money = outlet.money_in_operation;
          if (editing === outlet.id) return <li key={outlet.id}>
            <OutletForm outlet={outlet} onCancel={() => setEditing(null)}
              onSave={async (body) => { await updateMpesaOutlet(outlet.id, body); setEditing(null); await onChanged(); }} />
          </li>;
          return (
            <li key={outlet.id} className={money.due && outlet.active ? "outletCard due" : "outletCard"}>
              <h3>{outlet.display_name}{!outlet.active && <small className="muted"> · inactive</small>}</h3>
              <dl>
                <div><dt>Agent number</dt><dd>{outlet.agent_reference || "—"}</dd></div>
                <div><dt>Store number</dt><dd>{outlet.store_number || "—"}</dd></div>
                {!employee && <>
                  <div><dt>Money in operation</dt><dd className="outletMoney">{money.total == null ? "Not recorded yet" : amount(money.total)}</dd></div>
                  <div><dt>Cash</dt><dd className="outletMoney">{money.cash == null ? "—" : amount(money.cash)}</dd></div>
                  <div><dt>Float</dt><dd className="outletMoney">{money.float == null ? "—" : amount(money.float)}</dd></div>
                  <div><dt>Commission balance</dt><dd className="outletMoney">{money.commission_balance == null ? "Not recorded yet" : amount(money.commission_balance)}</dd></div>
                </>}
              </dl>
              {!employee && commissionSince(money) && <p className="muted">{commissionSince(money)}</p>}
              {money.due && outlet.active
                ? <p className="outletDue" role="status">{money.open_session ? "Update due: the last shift is still open. Close it with the count, then open today's shift."
                  : `Update due: no shift is open today${money.updated_on ? ` (cash and float last recorded ${money.updated_on})` : ""}. Open today's shift to record them.`}</p>
                : money.updated_on && <p className="muted">{money.open_session ? "Last counted" : "Recorded"} {money.updated_on}</p>}
              {canRead && !employee && money.open_session && <div className="actionRow">
                <button type="button" className="secondary" onClick={() => void readCommission(outlet)}>Record commission balance</button>
              </div>}
              {(canChange || canDelete) && <div className="actionRow">
                {canChange && <button type="button" className="secondary" onClick={() => setEditing(outlet.id)}>Edit</button>}
                {canChange && <button type="button" className="secondary" onClick={() => void toggle(outlet)}>{outlet.active ? "Deactivate" : "Reactivate"}</button>}
                {canDelete && <button type="button" className="danger" onClick={() => void remove(outlet)}>Delete</button>}
              </div>}
            </li>
          );
        })}
      </ul>
    </>
  );
}

// Closing: count the drawer, enter the float from the M-Pesa line, and compare the full amount with the opening.
// An employee counts blind: they enter what they count and the commission balance they read, never what was expected;
// the owner sees any difference.
function CloseShift({ dashboard, onClose, onCancel }) {
  const employee = Boolean(dashboard.employee);
  const [count, setCount] = useState(() => runningCount(dashboard.drawer));
  const [float, setFloat] = useState("");
  const [commission, setCommission] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const cash = countTotal(count);
  // The commission balance the app expects on the agent line now: the last reading plus what this shift earned.
  const expectedCommission = dashboard.commission_balance_now?.value;
  const commissionVariance = commission === "" || expectedCommission == null ? 0 : Number(commission) - Number(expectedCommission);
  const expectedCash = Number(dashboard.cash);
  const expectedFloat = Number(dashboard.float);
  const cashVariance = cash - expectedCash;
  const floatVariance = (Number(float) || 0) - expectedFloat;
  const total = cash + (Number(float) || 0);
  const opening = Number(dashboard.in_operation?.opening);
  const variance = !employee && (Math.abs(cashVariance) >= 0.005 || (float !== "" && Math.abs(floatVariance) >= 0.005));
  const submit = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await onClose({ actual_cash: cash.toFixed(2), actual_float: float, cash_count: countPayload(count), reason, commission_balance: commission });
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };
  return (
    <form className="formCard shiftForm" onSubmit={(event) => void submit(event)}>
      <h2>Close & reconcile shift</h2>
      <fieldset disabled={busy}>
        <RunningCountNote drawer={dashboard.drawer} />
        <CashCounter count={count} onChange={setCount} legend="Count the agency's own cash" />
        <FormField label="Float on the line" name="actual_float" type="number" min="0" step="0.01" required
          value={float} onChange={(event) => setFloat(event.target.value)} />
        {/* Everyone closes with the commission balance; an employee reads it blind, like the cash. */}
        <FormField label={`Commission balance (${businessCurrency()})`} name="commission_balance" type="number" inputMode="decimal"
          min="0" step="0.01" required placeholder="As shown on the agent line" value={commission} onChange={(event) => setCommission(event.target.value)} />
        {employee ? <p className="muted">Count carefully: the business owner checks your count against the shift's records.</p> : <dl className="reportPosition">
          <div><dt>Cash: counted vs expected</dt><dd>{amount(cash)} vs {amount(expectedCash)}{Math.abs(cashVariance) >= 0.005 && ` (${cashVariance > 0 ? "+" : ""}${cashVariance.toLocaleString()})`}</dd></div>
          <div><dt>Float: entered vs expected</dt><dd>{amount(float)} vs {amount(expectedFloat)}{float !== "" && Math.abs(floatVariance) >= 0.005 && ` (${floatVariance > 0 ? "+" : ""}${floatVariance.toLocaleString()})`}</dd></div>
          <div><dt>Commission: read vs expected</dt><dd>{commission === "" ? "—" : amount(commission)} vs {expectedCommission == null ? "not known yet" : amount(expectedCommission)}
            {Math.abs(commissionVariance) >= 0.005 && ` (${commissionVariance > 0 ? "+" : ""}${Number(commissionVariance.toFixed(2)).toLocaleString()})`}</dd></div>
          {dashboard.commission_shift && <div><dt>Commission earned this shift</dt><dd>{amount(dashboard.commission_shift.earned)}
            {dashboard.commission_shift.unknown > 0 && ` · ${dashboard.commission_shift.unknown} not worked out yet`}</dd></div>}
          <div><dt>Money in operation now vs at opening</dt><dd><strong>{amount(total)}</strong> vs {amount(opening)} ({total - opening >= 0 ? "+" : ""}{(total - opening).toLocaleString()})</dd></div>
        </dl>}
        {variance && <FormField label="Reason for the difference" name="reason" required value={reason}
          onChange={(event) => setReason(event.target.value)} />}
        <div className="actionRow">
          <button>Close shift</button>
          <button type="button" className="secondary" onClick={onCancel}>Cancel</button>
        </div>
      </fieldset>
      <FormError title="Could not close the shift." message={error} />
    </form>
  );
}
// A manager sets the cash and float to what they really are, with a reason. The difference is recorded as an
// adjustment (never an edit), so the books and the monthly report show it, and it can be reversed like any other.
function CorrectMoney({ dashboard, onDone, onCancel }) {
  const [cash, setCash] = useState(String(Number(dashboard.cash)));
  const [float, setFloat] = useState(String(Number(dashboard.float)));
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const cashChange = Number((Number(cash || 0) - Number(dashboard.cash)).toFixed(2));
  const floatChange = Number((Number(float || 0) - Number(dashboard.float)).toFixed(2));
  const total = Number(cash || 0) + Number(float || 0);
  const change = cashChange + floatChange;
  const changed = cashChange !== 0 || floatChange !== 0;
  const submit = async (event) => {
    event.preventDefault();
    if (!changed) return setError("Change the cash or the float to what it should be.");
    if (!(await confirmAction({ title: `Correct the money in operation to ${amount(total)}?`,
      text: `Cash ${signedFigure(cashChange)}, float ${signedFigure(floatChange)}. It is recorded as an adjustment with your reason.`,
      confirmButtonText: "Correct it" }))) return;
    setBusy(true);
    setError("");
    try {
      await postMpesaTransaction({ session: dashboard.session.id, transaction_type: "ADJUSTMENT", amount: (Math.abs(cashChange) + Math.abs(floatChange)).toFixed(2),
        cash_delta: cashChange.toFixed(2), float_delta: floatChange.toFixed(2), notes: reason, idempotency_key: crypto.randomUUID() });
      await onDone();
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };
  return (
    <form className="formCard shiftForm" onSubmit={(event) => void submit(event)} aria-label="Correct money in operation">
      <h2>Correct money in operation</h2>
      <p className="muted">Enter what the cash and float really are. Lower them to take money out, raise them to add it.</p>
      <fieldset disabled={busy}>
        <FormField label="Cash should be" name="cash" type="number" min="0" step="0.01" required value={cash} onChange={(event) => setCash(event.target.value)} />
        <FormField label="Float should be" name="float" type="number" min="0" step="0.01" required value={float} onChange={(event) => setFloat(event.target.value)} />
        <dl className="reportPosition">
          <div><dt>Money in operation: now vs corrected</dt><dd>{amount(dashboard.in_operation.total)} vs <strong>{amount(total)}</strong>{changed && ` (${signedFigure(change)})`}</dd></div>
        </dl>
        <FormField label="Reason" name="reason" required maxLength={240} placeholder="e.g. opening cash was counted twice" value={reason} onChange={(event) => setReason(event.target.value)} />
        <div className="actionRow">
          <button disabled={!changed}>Correct money in operation</button>
          <button type="button" className="secondary" onClick={onCancel}>Cancel</button>
        </div>
      </fieldset>
      <FormError title="Could not correct the money in operation." message={error} />
    </form>
  );
}

export function MpesaDashboardPage() {
  const { user } = useAuth();
  const canAddOutlet = Boolean(user?.permissions?.includes("mpesa.add_mpesaoutlet"));
  const canChangeOutlet = Boolean(user?.permissions?.includes("mpesa.change_mpesaoutlet"));
  const canDeleteOutlet = Boolean(user?.permissions?.includes("mpesa.delete_mpesaoutlet"));
  const canPost = Boolean(user?.permissions?.includes("mpesa.add_mpesatransaction"));
  const [addingOutlet, setAddingOutlet] = useState(false);
  const [dashboard, setDashboard] = useState();
  const [outlets, setOutlets] = useState([]);
  const [transactions, setTransactions] = useState([]);
  const [error, setError] = useState("");
  const [openingCount, setOpeningCount] = useState(emptyCount);
  const [openingOutlet, setOpeningOutlet] = useState("");
  const [openingFloat, setOpeningFloat] = useState("");
  const [opening, setOpening] = useState(emptyOpening);
  const [openingCommission, setOpeningCommission] = useState("");
  // The opening form starts from what the outlet last recorded, so the operator only changes what is different.
  const prefilledFor = useRef(null);
  const prefill = (outlet) => {
    prefilledFor.current = outlet?.id ?? null;
    const money = outlet?.money_in_operation;
    setOpeningCount(money?.cash == null ? emptyCount() : countFrom(money.cash_count, money.cash));
    setOpeningFloat(money?.float == null ? "" : String(Number(money.float)));
    setOpeningCommission(money?.commission_balance == null ? "" : String(Number(money.commission_balance)));
    setOpening(emptyOpening());
  };
  const canRecordCommission = Boolean(user?.permissions?.includes("mpesa.add_mpesacommissionentry"));
  const [closing, setClosing] = useState(false);
  const [correcting, setCorrecting] = useState(false);
  const [checking, setChecking] = useState(false);
  const [counting, setCounting] = useState(false);
  const [entering, setEntering] = useState(false);  // the notes of the waiting transactions
  const canCorrect = Boolean(user?.permissions?.includes("mpesa.reverse_mpesa_transaction"));
  const load = async () => {
    try {
      const [summary, outletRows, entries] = await Promise.all([
        getMpesaDashboard(),
        getMpesaOutlets(),
        getMpesaTransactions(),
      ]);
      setDashboard(summary);
      setOutlets(outletRows);
      if (!summary.session && prefilledFor.current == null) prefill(outletRows.find((outlet) => outlet.active));
      setTransactions(entries);
      setError("");
    } catch (err) {
      setError(err.message);
    }
  };
  useEffect(() => {
    void load();
  }, []);
  // A new business day starts at 00:00: reload everything so today's lists, balances and warnings start fresh. A count
  // or form being filled in is kept: only the figures behind it are read again.
  useNewBusinessDay(() => { if (closing || correcting || checking || counting || entering) void load(); else window.location.reload(); });
  // Other staff record on the same desk: refresh after changes, on return to the tab, and every 20 seconds.
  useLiveRefresh(load, { pollMs: 20000 });
  // A refresh that fails keeps the page and what is typed in it.
  if (error && !dashboard) return <ErrorState message={error} retry={load} />;
  if (!dashboard) return <Loading />;
  // An employee records the shift's transactions and counts at the close; the agency's money and commission are the owner's.
  const employee = Boolean(dashboard.employee);
  // The commission balance the app works out for each active outlet (last reading, plus commission since, less paid out), added up.
  const reading = outlets.filter((outlet) => outlet.active && outlet.money_in_operation).map((outlet) => outlet.money_in_operation);
  const known = reading.filter((money) => money.commission_balance != null);
  const commissionNow = reading.length ? {
    value: known.length ? known.reduce((sum, money) => sum + Number(money.commission_balance), 0) : null,
    detail: known.length === 1 && reading.length === 1 ? commissionSince(known[0]) : known.length && known.length < reading.length ? `${reading.length - known.length} ${reading.length - known.length === 1 ? "outlet" : "outlets"} not read yet` : "",
  } : null;
  // Only the open shift's transactions are shown; closing it starts the desk afresh. Closed shifts stay on record (Past shifts).
  // A reversed transaction and its reversal cancel out, so neither is listed (both stay on record and in the monthly report).
  const reversedIds = new Set(transactions.filter((entry) => entry.reversal_of).map((entry) => entry.reversal_of));
  const shiftTransactions = dashboard.session ? transactions.filter((entry) => entry.session === dashboard.session.id
    && entry.transaction_type !== "REVERSAL" && !reversedIds.has(entry.id)) : [];
  const addOutlet = async (body) => {
    await createMpesaOutlet(body);
    setAddingOutlet(false);
    await load();
  };
  const activeOutlets = outlets.filter((outlet) => outlet.active);
  const openingAt = activeOutlets.find((outlet) => String(outlet.id) === openingOutlet) || activeOutlets[0];
  const lastClose = openingAt?.money_in_operation;
  // One drawer for the whole business: the cash and float shown are all the money there, the shop's sales included.
  const open = async (event) => {
    event.preventDefault();
    const gaps = openingGaps(lastClose, countTotal(openingCount), openingFloat, opening);
    const commission = opening.commission && gaps.extraFloat > 0;
    if (
      !(await confirmAction({
        title: "Open this M-Pesa shift?",
        text: `Opening balances will be recorded for this agency session.${commission
          ? ` ${businessCurrency()} ${Number(opening.commissionAmount).toLocaleString()} of the float is recorded as Safaricom commission.` : ""}`,
        confirmButtonText: "Open shift",
      }))
    )
      return;
    try {
      await openMpesaSession({
        outlet: openingAt?.id,
        opening_cash: countTotal(openingCount).toFixed(2),
        opening_float: openingFloat,
        cash_count: countPayload(openingCount),
        commission_balance: openingCommission,
        difference_reason: gaps.cash || gaps.float ? opening.reason : "",
        ...(commission ? { commission: { period: `${opening.month}-01`, amount: opening.commissionAmount, idempotency_key: crypto.randomUUID() } } : {}),
      });
    } catch (err) {
      await showError("Could not open the shift.", err.message);
      return;
    }
    prefilledFor.current = null;  // the next opening starts from what this shift closes with
    await load();
  };
  const rebalance = async (type) => {
    if (!dashboard.session) return;
    const topUp = type === "FLOAT_TOPUP";
    const values = await askForm({
      title: topUp ? "Record float top-up" : "Record cash rebalance",
      text: topUp
        ? "Electronic float added to the agent line. The transaction cost leaves the same place on top of the float: 20,000 of float with a cost of 50 takes 20,050 out of the drawer. It is recorded as a cost of the agency. Say where the money came from: the agency's own drawer cash turned into float lowers its cash; another part's money, such as the shop's, is lent to the agency and owed back to it until you return it; money from outside the business is the owner's money put in. If the shop's money went onto the line before it was recorded and is already in the float, say so: the float stays as it is and only whose money it is gets recorded."
        : "Cash brought into the agency drawer. Say where it came from: another part's money, such as the shop's, is lent to the agency and owed back to it until you return it; money from outside the business is the owner's money put in.",
      confirmButtonText: "Record transaction",
      fields: [
        { name: "source", label: "Paid from", type: "select", required: true,
          options: sourceChoices(dashboard.sources, amount, { withDrawer: topUp }) },
        { name: "amount", label: topUp ? "Float bought" : "Cash received", type: "number", required: true },
        ...(topUp ? [{ name: "cost", label: "Transaction cost, on top of the float", type: "number", value: USUAL_TOPUP_COST, placeholder: "Empty when it was free" },
          { name: "already", label: "Is this money already in the float?", type: "select", value: "NO",
          options: [["NO", "No, it goes onto the agent line now"], ["YES", "Yes, it is already in the float that was counted"]] }] : []),
        { name: "reference", label: "Reference, e.g. the M-Pesa code" },
        { name: "notes", label: "Notes", placeholder: topUp ? "e.g. bought from the bank agent" : "e.g. brought from the shop" },
      ],
    });
    if (!values) return;
    try {
      await postMpesaTransaction({
        session: dashboard.session.id,
        transaction_type: type,
        amount: values.amount,
        paid_by: values.source,
        transaction_cost: topUp ? values.cost : undefined,
        already_in_float: topUp && values.already === "YES",
        provider_reference: values.reference || undefined,
        notes: values.notes,
        idempotency_key: crypto.randomUUID(),
      });
    } catch (err) {
      await showError(topUp ? "Could not record the float top-up." : "Could not record the cash rebalance.", err.message);
      return;
    }
    await load();
  };
  // Another part's money lent to the agency (e.g. the shop's, when the float was low) goes back to it here.
  const owedParts = dashboard.owed_to_parts || [];
  const returnMoney = async () => {
    if (!dashboard.session || !owedParts.length) return;
    const values = await askForm({
      title: owedParts.length === 1 ? `Return money to ${owedParts[0].label}` : "Return money to another part",
      text: `The agency owes ${owedParts.map((row) => `${row.label} ${amount(row.amount)}`).join(" and ")}. Return all of it or part of it now, out of the agency's cash or its float, into the place it goes back to. The rest stays owed.`,
      confirmButtonText: "Record the return",
      fields: [
        { name: "to", label: "Goes back to", type: "select", required: true, value: `${owedParts[0].part}:CASH`,
          options: owedParts.flatMap((row) => [["CASH", "cash in the drawer"], ["MPESA", "M-Pesa till"], ["BANK", "bank"], ["OTHER", "other place"]]
            .map(([place, words]) => [`${row.part}:${place}`, `${row.label}'s money: ${words}`])) },
        { name: "from", label: "Out of the agency's", type: "select", required: true, value: "CASH",
          options: [["CASH", `cash (${amount(dashboard.cash)} now)`], ["FLOAT", `float (${amount(dashboard.float)} now)`]] },
        { name: "amount", label: "Amount returned", type: "number", required: true, value: owedParts.length === 1 ? String(owedParts[0].amount) : "",
          max: String(Math.max(...owedParts.map((row) => Number(row.amount)))) },
        { name: "notes", label: "Notes", placeholder: "e.g. float enough again" },
      ],
    });
    if (!values) return;
    try {
      await postMpesaTransaction({ session: dashboard.session.id, transaction_type: "PART_RETURN", amount: values.amount, paid_by: values.to,
        return_from: values.from, notes: values.notes, idempotency_key: crypto.randomUUID() });
    } catch (err) {
      await showError("Could not record the return.", err.message);
      return;
    }
    await load();
  };
  const close = async (body) => {
    await reconcileMpesaSession(dashboard.session.id, body);
    setClosing(false);
    await load();
  };
  const countMoney = async (body) => {
    await recordMpesaMoneyCheck(dashboard.session.id, body);
    setChecking(false);
    await load();
  };
  // The notes and coins in the drawer: the cash transactions wait, any number of them, until the person enters
  // their notes together. Nothing opens by itself between two customers.
  const drawer = dashboard.session ? dashboard.drawer : null;
  const waiting = drawer?.pending || [];
  const asking = entering && !closing && !checking && !counting && waiting.length > 0;
  const saveNotes = async (body) => {
    const updated = await saveMpesaNotes(dashboard.session.id, body);
    setDashboard((old) => ({ ...old, drawer: updated }));
    setCounting(false);
    setEntering(false);
    // Back to the deposit and withdrawal forms, for the next customer.
    requestAnimationFrame(() => document.querySelector(".mpesaDesk")?.scrollIntoView?.({ behavior: "smooth", block: "start" }));
  };
  const enterNotes = () => {
    setEntering(true);
    setCounting(false);
    requestAnimationFrame(() => document.querySelector(".notesForm")?.scrollIntoView?.({ behavior: "smooth", block: "start" }));
  };
  // The shift runs the day, 6 am to 11 pm; after 11 pm it is closed before anything more is recorded.
  const week = shiftState(dashboard.session);
  return (
    <>
      <span className="eyebrow">{employee ? "Your shift" : "The agency's own money only"}</span>
      <h1>M-Pesa Agent</h1>
      {employee ? <p className="privacyNotice">
        The business owner opens the day's shift from 6 am. Record each deposit, withdrawal and airtime sale as you do it. By 11 pm,
        count the cash, enter the float and close the shift. The business owner checks each count.
      </p> : <p className="privacyNotice">
        Agency deposits, withdrawals and airtime sales move cash and electronic float. The cash and float are your
        business's stock for the agency, like goods on the shelves, and the amounts customers deposit or withdraw are
        never sales. The commission is the profit, the way a charger bought at 100 and sold at 200 makes 100.
      </p>}
      {!employee && drawer && <NotesStrip drawer={drawer} onCount={() => setCounting(true)} onEnter={enterNotes} />}
      {employee ? <div className="metrics">
        <MetricCard label="Transactions this shift">{dashboard.transaction_count}</MetricCard>
      </div> : <div className="metrics">
        <MetricCard label="Money in operation">
          {amount(dashboard.in_operation.total)}
          {dashboard.session && <small className="muted"> · opened with {amount(dashboard.in_operation.opening)}</small>}
        </MetricCard>
        <MetricCard label="Current cash">{amount(dashboard.cash)}</MetricCard>
        {(dashboard.owed_to_parts || []).map((row) => <MetricCard key={row.part} label={`Owed to ${row.label}`}>
          {amount(row.amount)}
          <small className="muted"> · {row.label}'s money in the agency, to return when the float is enough</small>
        </MetricCard>)}
        <MetricCard label="Current float">{amount(dashboard.float)}</MetricCard>
        {commissionNow && <MetricCard label="Commission balance">
          {commissionNow.value == null ? "Not recorded yet" : amount(commissionNow.value)}
          {commissionNow.detail && <small className="muted"> · {commissionNow.detail}</small>}
        </MetricCard>}
        <MetricCard label="Deposits this shift">
          {businessCurrency()} {dashboard.deposits}
        </MetricCard>
        <MetricCard label="Withdrawals this shift">
          {businessCurrency()} {dashboard.withdrawals}
        </MetricCard>
        <MetricCard label="Airtime sold this shift">
          {businessCurrency()} {dashboard.airtime ?? 0}
        </MetricCard>
        <MetricCard label="Transactions">
          {dashboard.transaction_count}
        </MetricCard>
        {dashboard.commission_shift && <MetricCard label="Commission this shift">
          {amount(dashboard.commission_shift.earned)}
          {dashboard.commission_shift.unknown > 0 && <small className="muted"> · {dashboard.commission_shift.unknown} not worked out yet</small>}
        </MetricCard>}
        {dashboard.commission_month && <MetricCard label={`${dashboard.commission_month.label} commission, expected`}>
          {amount(dashboard.commission_month.forecast)}
          <small className="muted"> · {amount(dashboard.commission_month.so_far)} so far, {dashboard.commission_month.days_left} {dashboard.commission_month.days_left === 1 ? "working day" : "working days"} left</small>
          {Number(dashboard.commission_month.beyond) >= 0.5 && <small className="muted"> · {amount(dashboard.commission_month.beyond)} of it seen only on the commission balance</small>}
        </MetricCard>}
      </div>}
      {!employee && <>
        {dashboard.session && <ShiftChart transactions={shiftTransactions} openedAt={dashboard.session.opened_at} />}
        <PartBooks part="MPESA" refreshKey={dashboard.transaction_count} />
        <MpesaAnalysis refreshKey={dashboard.transaction_count} />
        <MonthlyReport />
        <PastShifts />
      </>}
      <section className="outletSection" aria-labelledby="outlets-heading">
        <div className="sectionHeading">
          <h2 id="outlets-heading">Outlets</h2>
          {canAddOutlet && !addingOutlet && <button type="button" className="secondary" onClick={() => setAddingOutlet(true)}>Add outlet</button>}
        </div>
        <OutletCards outlets={outlets} canChange={canChangeOutlet} canDelete={canDeleteOutlet} canRead={canPost} onChanged={load} employee={employee} />
        {canAddOutlet && addingOutlet && <OutletForm onSave={addOutlet} onCancel={() => setAddingOutlet(false)} />}
      </section>
      {!dashboard.session && employee ? (
        <p className="formNotice" role="status">No shift is open. The business owner opens the day's shift from 6 am; then record each transaction here and close the shift by 11 pm with the count.</p>
      ) : !dashboard.session ? (
        <>
        <form
          className="formCard shiftForm"
          onSubmit={(event) => void open(event)}
        >
          <h2>Open today's M-Pesa shift</h2>
          <p className="muted">The shift runs today from 6 am to 11 pm. Count the cash and float again when you close it.</p>
          {!outlets.length && (
            <p>
              {canAddOutlet
                ? "Add your M-Pesa agent outlet (Add outlet, above) before opening a shift."
                : "No active outlet exists. Ask the business owner to add one on this page."}
            </p>
          )}
          <label>
            Outlet
            <select name="outlet" required value={openingAt ? String(openingAt.id) : ""}
              onChange={(event) => { setOpeningOutlet(event.target.value); prefill(activeOutlets.find((outlet) => String(outlet.id) === event.target.value)); }}>
              {activeOutlets.map((outlet) => (
                <option key={outlet.id} value={outlet.id}>
                  {outlet.display_name}
                </option>
              ))}
            </select>
          </label>
          <CashCounter count={openingCount} onChange={setOpeningCount} legend="Opening cash: the agency's own cash" />
          <FormField
            label="Opening float"
            name="opening_float"
            type="number"
            min="0"
            step="0.01"
            required
            value={openingFloat}
            onChange={(event) => setOpeningFloat(event.target.value)}
          />
          {!employee && <><FormField
            label={`Commission balance (${businessCurrency()})`}
            name="commission_balance"
            type="number"
            inputMode="decimal"
            min="0"
            step="0.01"
            required
            placeholder="As shown on the agent line"
            value={openingCommission}
            onChange={(event) => setOpeningCommission(event.target.value)}
          />
          <p className="muted">{lastClose?.commission_balance == null
            ? "Read the commission balance off the agent line. The shift's first transaction is measured from it."
            : Number(openingCommission) < Number(lastClose.commission_balance) && openingCommission !== ""
              ? `Lower than ${amount(lastClose.commission_balance)}: Safaricom paid the commission out since then.`
              : Number(lastClose.commission_worked_out) > 0 || Number(lastClose.commission_paid_out) > 0
                ? `Filled in with ${amount(lastClose.commission_balance)}: ${commissionSince(lastClose).replace(/^Last/, "last")}. Change it if the agent line shows a different balance.`
                : `Filled in with the last reading, ${amount(lastClose.commission_balance)}. Change it if the agent line shows a different balance.`}</p>
          <OpeningCheck last={lastClose} cash={countTotal(openingCount)} electronicFloat={openingFloat} opening={opening}
            onChange={setOpening} canRecordCommission={canRecordCommission} /></>}
          <button disabled={!outlets.length}>Open shift</button>
        </form>
        </>
      ) : (
        <>
          {week.state === "over" && !closing && (
            <div className="subscriptionBanner warn staleShift" role="alert">
              <span>This shift ended at 11 pm {week.label === "today" ? "today" : `on ${week.label}`} and is still open. Nothing more can be
                recorded on it: count the cash and float and close it, then open today's shift.</span>
              <button type="button" onClick={() => setClosing(true)}>Close previous shift</button>
            </div>
          )}
          {week.state === "running" && <p className="muted">Shift opened {when(dashboard.session.opened_at)}. Close it by 11 pm {week.label === "today" ? "tonight" : `on ${week.label}`} with the count.</p>}
          {!employee && <p className="muted shiftOpening">Opened with cash <b>{amount(dashboard.session.opening_cash)}</b>, float <b>{amount(dashboard.session.opening_float)}</b> and
            commission balance <b>{dashboard.session.opening_commission_balance == null ? "not read" : amount(dashboard.session.opening_commission_balance)}</b>.</p>}
          <div className="deskActions">
            {/* Topping up the float and bringing in cash move the business's money: the owner records them. */}
            {!employee && <>
              <button onClick={() => void rebalance("FLOAT_TOPUP")}>
                Float top-up
              </button>
              <button onClick={() => void rebalance("CASH_REBALANCE")}>
                Cash rebalance
              </button>
              {owedParts.length > 0 && <button onClick={() => void returnMoney()}>
                {owedParts.length === 1 ? `Return money to ${owedParts[0].label}` : "Return money to another part"}
              </button>}
            </>}
            {!employee && <button className="secondary" onClick={() => setChecking(true)}>
              Check money now
            </button>}
            {canCorrect && !employee && <button className="secondary" onClick={() => setCorrecting(true)}>
              Correct money in operation
            </button>}
            <button className="secondary" onClick={() => setClosing(true)}>
              Close & reconcile shift
            </button>
          </div>
          {correcting && <CorrectMoney dashboard={dashboard} onCancel={() => setCorrecting(false)} onDone={async () => { setCorrecting(false); await load(); }} />}
          {closing && <CloseShift dashboard={dashboard} onClose={close} onCancel={() => setClosing(false)} />}
          {checking && !closing && <MoneyCheckForm dashboard={dashboard} onCount={countMoney} onCancel={() => setChecking(false)} />}
          {!employee && <MoneyChecks session={dashboard.session} />}
          {counting && <CountDrawerForm drawer={drawer} onSave={saveNotes} onCancel={() => setCounting(false)} />}
          {asking && <NotesForm items={waiting} employee={employee} onSave={saveNotes}
            onLater={() => setEntering(false)} onCount={() => setCounting(true)} />}
          {!asking && !counting && waiting.length > 0 && <WaitingNotes waiting={waiting} onEnter={enterNotes} />}
          <div className="deskGrid mpesaDesk">
            <MpesaDepositForm
              sessionId={dashboard.session.id}
              availableCash={dashboard.cash}
              availableFloat={dashboard.float}
              employee={employee}
              onPosted={load}
            />
            <MpesaWithdrawalForm
              sessionId={dashboard.session.id}
              availableCash={dashboard.cash}
              availableFloat={dashboard.float}
              employee={employee}
              onPosted={load}
            />
            <MpesaAirtimeForm
              sessionId={dashboard.session.id}
              availableCash={dashboard.cash}
              availableFloat={dashboard.float}
              employee={employee}
              onPosted={load}
            />
          </div>
        </>
      )}
      <CustomerTransactionList title="Deposits" type="CUSTOMER_DEPOSIT" transactions={shiftTransactions} onChanged={load} />
      <CustomerTransactionList title="Withdrawals" type="CUSTOMER_WITHDRAWAL" transactions={shiftTransactions} onChanged={load} />
      <CustomerTransactionList title="Airtime sold" type="AIRTIME_SALE" transactions={shiftTransactions} onChanged={load} />
      <section>
        <h2>Agency transactions this shift</h2>
        {!shiftTransactions.length ? (
          <Empty>{dashboard.session ? "No transactions in this shift yet." : "No shift open. Open a shift to start recording."}</Empty>
        ) : (
          <Paged rows={shiftTransactions} size={20} noun="transactions">{(pageRows) => (
          <div className={`table ledgerTable agencyLedger${employee ? "" : " withCommission"}`}>
            <div>
              <b>Reference</b>
              <b>Type</b>
              <b>Amount</b>
              <b>Cash effect</b>
              <b>Float effect</b>
              {!employee && <b>Commission</b>}
              <b>Action</b>
            </div>
            {pageRows.map((entry) => (
              <div key={entry.id}>
                <span>
                  {entry.provider_reference || entry.internal_reference}
                </span>
                <span>{entry.transaction_type === "PART_RETURN" ? "MONEY RETURNED" : entry.transaction_type.replaceAll("_", " ")}</span>
                <span>{businessCurrency()} {figure(entry.amount)}
                  {Number(entry.transaction_cost) > 0 && <small className="muted"> + {figure(entry.transaction_cost)} transaction cost</small>}</span>
                <span>{signedFigure(entry.cash_delta)}</span>
                <span>{signedFigure(entry.float_delta)}</span>
                {!employee && <span title={entry.commission_source === "learned" ? "Worked out by the app from earlier readings" : undefined}>{earnedLabel(entry)}</span>}
                <span className="agencyActions">
                  {user?.permissions?.includes("mpesa.reverse_mpesa_transaction") && <CorrectTransaction entry={entry} onDone={load} employee={employee} />}
                  {/* Money moved to or from an investment is undone on the Investments page, which fixes both sides. */}
                  {!["REVERSAL", "INVESTMENT"].includes(entry.transaction_type) &&
                    !entry.reversal_of && (
                      <button
                        className="danger"
                        onClick={async () => {
                          const values = await askForm({
                            title: "Cancel this M-Pesa transaction?",
                            text: "This cancels it and puts the cash and float back. The original stays in the history.",
                            confirmButtonText: "Cancel transaction",
                            fields: [{ name: "reason", label: "Reason", required: true, placeholder: "e.g. entered twice" }],
                          });
                          if (!values) return;
                          try {
                            await reverseMpesaTransaction(entry.id, values.reason);
                          } catch (err) {
                            await showError("Could not reverse the transaction.", err.message);
                            return;
                          }
                          await load();
                        }}
                      >
                        Reverse
                      </button>
                    )}
                </span>
              </div>
            ))}
          </div>
          )}</Paged>
        )}
      </section>
    </>
  );
}
