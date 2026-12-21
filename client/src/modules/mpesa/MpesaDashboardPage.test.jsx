import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

vi.mock("../../core/auth/AuthContext", () => ({ useAuth: () => ({ user: { permissions: ["mpesa.add_mpesaoutlet", "mpesa.change_mpesaoutlet", "mpesa.delete_mpesaoutlet", "mpesa.reverse_mpesa_transaction", "mpesa.add_mpesatransaction"] } }) }));
vi.mock("./api", () => ({
  getMpesaDashboard: vi.fn(), getMpesaAnalysis: vi.fn(async () => ({ days: [], hours: [], sizes: [], commission_by_kind: [], working_days: 30, unknown: 0 })), getCommissionAdvice: vi.fn(async () => ({ earned: null, ask: true, reason: "new" })), getMpesaOutlets: vi.fn(), getMpesaTransactions: vi.fn(), createMpesaOutlet: vi.fn(),
  updateMpesaOutlet: vi.fn(), deleteMpesaOutlet: vi.fn(), getMpesaReportMonths: vi.fn(async () => []), getPastMpesaShifts: vi.fn(async () => []), getMpesaShiftTransactions: vi.fn(), downloadMpesaReport: vi.fn(), openMpesaSession: vi.fn(), postMpesaTransaction: vi.fn(), reconcileMpesaSession: vi.fn(), recordMpesaMoneyCheck: vi.fn(), saveMpesaNotes: vi.fn(), recordMpesaCommissionBalance: vi.fn(), reverseMpesaTransaction: vi.fn(),
}));
import * as api from "./api";
vi.mock("../../core/ui/alerts", () => ({ confirmAction: vi.fn(async () => true), askForm: vi.fn(), showError: vi.fn() }));
import * as alerts from "../../core/ui/alerts";
import { MpesaDashboardPage } from "./MpesaDashboardPage";

const dashboard = { session: null, cash: 0, float: 0, deposits: 0, withdrawals: 0, transaction_count: 0, commission: 0, in_operation: { total: 0, opening: 0 } };
const outlet = (id, name, money) => ({ id, display_name: name, agent_reference: "123456", store_number: "654321", active: true, money_in_operation: money });

beforeEach(() => {
  api.getMpesaDashboard.mockResolvedValue(dashboard);
  api.getMpesaTransactions.mockResolvedValue([]);
  api.getMpesaOutlets.mockResolvedValue([
    outlet(1, "Main till", { cash: "3000.00", float: "7000.00", total: "10000.00", updated_on: "2026-09-26", due: false }),
    outlet(2, "Market till", { cash: "2000.00", float: "5000.00", total: "7000.00", updated_on: "2026-09-25", due: true }),
  ]);
});

it("always shows each outlet's numbers and money in operation, flagging a due update", async () => {
  render(<MpesaDashboardPage />);
  const main = (await screen.findByRole("heading", { name: "Main till" })).closest("li");
  expect(main).toHaveTextContent("123456");
  expect(main).toHaveTextContent("654321");
  expect(main).toHaveTextContent("10,000");
  expect(main).not.toHaveClass("due");
  const market = screen.getByRole("heading", { name: "Market till" }).closest("li");
  expect(market).toHaveClass("due");
  expect(within(market).getByRole("status")).toHaveTextContent("Update due");
});

it("keeps the add-outlet form behind a button", async () => {
  render(<MpesaDashboardPage />);
  const button = await screen.findByRole("button", { name: "Add outlet" });
  expect(screen.queryByLabelText("Store number")).not.toBeInTheDocument();
  fireEvent.click(button);
  expect(screen.getByLabelText("Agent number")).toBeInTheDocument();
  expect(screen.getByLabelText("Store number")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(screen.queryByLabelText("Store number")).not.toBeInTheDocument();
});


it("edits an outlet's name and numbers in place", async () => {
  api.updateMpesaOutlet.mockResolvedValue({});
  render(<MpesaDashboardPage />);
  const main = (await screen.findByRole("heading", { name: "Main till" })).closest("li");
  fireEvent.click(within(main).getByRole("button", { name: "Edit" }));
  expect(screen.getByLabelText("Agent number")).toHaveValue("123456");
  fireEvent.change(screen.getByLabelText("Store number"), { target: { value: "999999" } });
  fireEvent.click(screen.getByRole("button", { name: "Save outlet" }));
  await waitFor(() => expect(api.updateMpesaOutlet).toHaveBeenCalledWith(1, { display_name: "Main till", agent_reference: "123456", store_number: "999999" }));
});

it("shows why an outlet with history cannot be deleted", async () => {
  api.deleteMpesaOutlet.mockRejectedValue(new Error("This outlet has shift history and cannot be deleted. Deactivate it instead."));
  render(<MpesaDashboardPage />);
  const market = (await screen.findByRole("heading", { name: "Market till" })).closest("li");
  fireEvent.click(within(market).getByRole("button", { name: "Delete" }));
  expect(await screen.findByText(/Deactivate it instead/)).toBeInTheDocument();
});


it("shows only the open shift's transactions, and none once no shift is open", async () => {
  const entry = (id, session) => ({ id, session, internal_reference: `MPA-${id}`, transaction_type: "CUSTOMER_DEPOSIT", amount: "500.00",
    cash_delta: "500.00", float_delta: "-500.00", occurred_at: new Date().toISOString(), customer_phone: "254712345678",
    customer_id_number: "12345678", provider_reference: null, reversal_of: null });
  api.getMpesaTransactions.mockResolvedValue([entry(1, 7), entry(2, 8)]);
  api.getMpesaDashboard.mockResolvedValue({ ...dashboard, session: { id: 8, opened_at: new Date().toISOString() }, cash: "1000", float: "1000" });
  const { unmount } = render(<MpesaDashboardPage />);
  expect(await screen.findByRole("heading", { name: "Deposits this shift (1)" })).toBeInTheDocument();
  expect(screen.getByText("MPA-2")).toBeInTheDocument();
  expect(screen.queryByText("MPA-1")).not.toBeInTheDocument();
  expect(screen.queryByText("COMMISSION")).not.toBeInTheDocument();
  unmount();
  api.getMpesaDashboard.mockResolvedValue(dashboard);
  render(<MpesaDashboardPage />);
  expect(await screen.findByRole("heading", { name: "Deposits this shift (0)" })).toBeInTheDocument();
  expect(screen.getByText("No shift open. Open a shift to start recording.")).toBeInTheDocument();
});

it("leaves a reversed transaction and its reversal out of every list", async () => {
  const at = new Date().toISOString();
  const base = { session: 8, occurred_at: at, customer_phone: "254712345678", customer_id_number: "12345678", provider_reference: null };
  api.getMpesaTransactions.mockResolvedValue([
    { ...base, id: 1, internal_reference: "MPA-KEPT", transaction_type: "CUSTOMER_DEPOSIT", amount: "500.00", cash_delta: "500", float_delta: "-500", reversal_of: null },
    { ...base, id: 2, internal_reference: "MPA-WRONG", transaction_type: "CUSTOMER_DEPOSIT", amount: "700.00", cash_delta: "700", float_delta: "-700", reversal_of: null },
    { ...base, id: 3, internal_reference: "MPR-UNDO", transaction_type: "REVERSAL", amount: "700.00", cash_delta: "-700", float_delta: "700", reversal_of: 2 },
  ]);
  api.getMpesaDashboard.mockResolvedValue({ ...dashboard, session: { id: 8, opened_at: at }, cash: "1500", float: "4500" });
  render(<MpesaDashboardPage />);
  expect(await screen.findByRole("heading", { name: "Deposits this shift (1)" })).toBeInTheDocument();
  expect(screen.getByText("MPA-KEPT")).toBeInTheDocument();
  expect(screen.queryByText("MPA-WRONG")).not.toBeInTheDocument();
  expect(screen.queryByText("MPR-UNDO")).not.toBeInTheDocument();
});

it("lets a manager correct the money in operation down, with a reason", async () => {
  api.getMpesaDashboard.mockResolvedValue({ ...dashboard, session: { id: 8, opened_at: new Date().toISOString() }, cash: "20000.00", float: "30000.00",
    in_operation: { total: "50000.00", opening: "50000.00" } });
  api.postMpesaTransaction.mockResolvedValue({});
  render(<MpesaDashboardPage />);
  fireEvent.click(await screen.findByRole("button", { name: "Correct money in operation" }));
  const form = screen.getByRole("form", { name: "Correct money in operation" });
  expect(within(form).getByLabelText("Cash should be")).toHaveValue(20000);
  expect(within(form).getByRole("button", { name: "Correct money in operation" })).toBeDisabled();
  fireEvent.change(within(form).getByLabelText("Cash should be"), { target: { value: "15000" } });
  fireEvent.change(within(form).getByLabelText("Reason"), { target: { value: "Opening cash counted twice" } });
  expect(form).toHaveTextContent("(−5,000.00)");
  fireEvent.click(within(form).getByRole("button", { name: "Correct money in operation" }));
  await waitFor(() => expect(api.postMpesaTransaction).toHaveBeenCalled());
  expect(api.postMpesaTransaction.mock.calls[0][0]).toEqual(expect.objectContaining({ session: 8, transaction_type: "ADJUSTMENT", amount: "5000.00",
    cash_delta: "-5000.00", float_delta: "0.00", notes: "Opening cash counted twice" }));
});

it("opens a shift filled in with what the outlet last recorded, commission balance included", async () => {
  api.getMpesaOutlets.mockResolvedValue([
    outlet(1, "Main till", { cash: "3050.00", float: "7000.00", total: "10050.00", updated_on: "2026-10-09", due: true,
      cash_count: { 1000: 3, 500: 0, 200: 0, 100: 0, 50: 1, coins: "0.00" }, commission_balance: "1250.50",
      commission_read: "1214.50", commission_worked_out: "36.00", commission_paid_out: "0", commission_unknown: 1 }),
    outlet(2, "Market till", { cash: null, float: null, total: null, updated_on: null, due: true, cash_count: {}, commission_balance: null }),
  ]);
  api.openMpesaSession.mockResolvedValue({});
  render(<MpesaDashboardPage />);
  const main = (await screen.findByRole("heading", { name: "Main till" })).closest("li");
  expect(main).toHaveTextContent("Commission balance");
  expect(main).toHaveTextContent("1,250.5");
  expect(main).toHaveTextContent("Last read KSh 1,214.5 · + KSh 36 worked out since · 1 transaction not worked out yet");
  await waitFor(() => expect(screen.getByLabelText("Opening float")).toHaveValue(7000));
  expect(screen.getByLabelText("Number of 1000 notes")).toHaveValue(3);
  expect(screen.getByLabelText("Physical cash total")).toHaveTextContent("3,050");
  expect(screen.getByLabelText(/Commission balance \(/)).toHaveValue(1250.5);
  fireEvent.change(screen.getByLabelText(/Commission balance \(/), { target: { value: "0" } });
  expect(screen.getByText(/Safaricom paid the commission out/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Open shift" }));
  await waitFor(() => expect(api.openMpesaSession).toHaveBeenCalledWith(expect.objectContaining({
    outlet: 1, opening_cash: "3050.00", opening_float: "7000", commission_balance: "0" })));
  fireEvent.change(screen.getByRole("combobox", { name: "Outlet" }), { target: { value: "2" } });
  expect(screen.getByLabelText("Opening float")).toHaveValue(null);
  expect(screen.getByLabelText(/Commission balance \(/)).toHaveValue(null);
});

it("records the commission balance during a shift that opened without one", async () => {
  api.getMpesaOutlets.mockResolvedValue([
    outlet(1, "Main till", { cash: "3000.00", float: "7000.00", total: "10000.00", updated_on: "2026-10-10", due: false, cash_count: {},
      commission_balance: null, open_session: 8 }),
    outlet(2, "Market till", { cash: null, float: null, total: null, updated_on: null, due: true, cash_count: {}, commission_balance: null, open_session: null }),
  ]);
  alerts.askForm.mockResolvedValue({ balance: "2,400" });
  api.recordMpesaCommissionBalance.mockResolvedValue({});
  render(<MpesaDashboardPage />);
  const main = (await screen.findByRole("heading", { name: "Main till" })).closest("li");
  expect(main).toHaveTextContent("Not recorded yet");
  const market = screen.getByRole("heading", { name: "Market till" }).closest("li");
  expect(within(market).queryByRole("button", { name: "Record commission balance" })).not.toBeInTheDocument();
  fireEvent.click(within(main).getByRole("button", { name: "Record commission balance" }));
  await waitFor(() => expect(api.recordMpesaCommissionBalance).toHaveBeenCalledWith(8, "2,400"));
});

// Each part keeps its own money: the agency's page and shift are its own cash and float, never the shop's sales money.
it("counts and shows only the agency's own money, even with one drawer", async () => {
  api.getMpesaDashboard.mockResolvedValue({ ...dashboard, session: { id: 5, outlet: 1, opening_cash: "10000", opening_float: "20000" },
    cash: "12000.00", float: "18000.00", in_operation: { total: 30000, opening: 30000 } });
  api.getMpesaOutlets.mockResolvedValue([outlet(1, "Main till", { cash: "12000.00", float: "18000.00", total: "30000.00", updated_on: "2026-09-26", due: false })]);
  api.reconcileMpesaSession.mockResolvedValue({});
  render(<MpesaDashboardPage />);
  const main = (await screen.findByRole("heading", { name: "Main till" })).closest("li");
  expect(main).not.toHaveTextContent("shop sales");
  expect(screen.getByText("Current cash").closest("article")).toHaveTextContent("KSh 12,000");
  expect(screen.getByText("Money in operation", { selector: ".metrics *" }).closest("article")).toHaveTextContent("KSh 30,000 · opened with KSh 30,000");
  fireEvent.click(screen.getByRole("button", { name: /Close & reconcile shift/ }));
  fireEvent.change(screen.getByLabelText("Float on the line"), { target: { value: "18000" } });
  expect(screen.getByText(/Float: entered vs expected/).nextSibling).toHaveTextContent("KSh 18,000 vs KSh 18,000");
});

it("shows the shift's opening cash, float and commission, closes with all three, and each transaction's commission", async () => {
  api.getMpesaDashboard.mockResolvedValue({ ...dashboard, session: { id: 5, outlet: 1, opening_cash: "10000", opening_float: "20000", opening_commission_balance: "1200" },
    cash: "12000.00", float: "18000.00", in_operation: { total: 30000, opening: 30000 },
    commission_shift: { earned: "36", measured: 1, learned: 1, unknown: 0 }, commission_balance_now: { value: "1236" } });
  api.getMpesaOutlets.mockResolvedValue([outlet(1, "Main till", { cash: "12000.00", float: "18000.00", total: "30000.00", updated_on: "2026-09-26", due: false })]);
  api.getMpesaTransactions.mockResolvedValue([
    { id: 1, session: 5, transaction_type: "CUSTOMER_WITHDRAWAL", amount: "2000", cash_delta: "-2000", float_delta: "2000", internal_reference: "MP-1",
      occurred_at: new Date().toISOString(), commission_earned: "18.00", commission_source: "measured" },
    { id: 2, session: 5, transaction_type: "CUSTOMER_WITHDRAWAL", amount: "1500", cash_delta: "-1500", float_delta: "1500", internal_reference: "MP-2",
      occurred_at: new Date().toISOString(), commission_earned: "18.00", commission_source: "learned" },
  ]);
  api.reconcileMpesaSession.mockResolvedValue({});
  render(<MpesaDashboardPage />);
  expect(await screen.findByText(/Opened with cash/)).toHaveTextContent("Opened with cash KSh 10,000, float KSh 20,000 and commission balance KSh 1,200.");
  const ledger = screen.getByRole("heading", { name: "Agency transactions this shift" }).parentElement;
  expect(within(ledger).getByText("Commission")).toBeInTheDocument();
  expect(within(ledger).getByText("≈ 18")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /Close & reconcile shift/ }));
  fireEvent.change(screen.getByLabelText("Float on the line"), { target: { value: "18000" } });
  fireEvent.change(screen.getByLabelText("Commission balance (KSh)"), { target: { value: "1240" } });
  expect(screen.getByText(/Commission: read vs expected/).nextSibling).toHaveTextContent("KSh 1,240 vs KSh 1,236 (+4)");
  expect(screen.getByText(/Commission earned this shift/).nextSibling).toHaveTextContent("KSh 36");
  fireEvent.change(screen.getByLabelText("Reason for the difference"), { target: { value: "cash not counted in this test" } });
  fireEvent.click(screen.getByRole("button", { name: "Close shift" }));
  await waitFor(() => expect(api.reconcileMpesaSession).toHaveBeenCalledWith(5, expect.objectContaining({ actual_float: "18000", commission_balance: "1240" })));
});

it("shows the worked-out commission balance in the top figures, added up over the outlets", async () => {
  api.getMpesaOutlets.mockResolvedValue([
    outlet(1, "Main till", { cash: "3000.00", float: "7000.00", total: "10000.00", updated_on: "2026-10-16", due: false, commission_balance: "1250.50" }),
    outlet(2, "Market till", { cash: "2000.00", float: "5000.00", total: "7000.00", updated_on: "2026-10-16", due: false, commission_balance: "300.00" }),
  ]);
  render(<MpesaDashboardPage />);
  await screen.findByRole("heading", { name: "Main till" });
  const card = screen.getByText("Commission balance", { selector: ".metrics *" }).closest("article");
  expect(card).toHaveTextContent("1,550.5");
});

it("shows an employee the shift to record on, never the agency's money or commission, and closes with a blind count", async () => {
  api.getMpesaDashboard.mockResolvedValue({ employee: true, session: { id: 8, opened_at: new Date().toISOString() }, transaction_count: 3 });
  api.getMpesaOutlets.mockResolvedValue([outlet(1, "Main till", { updated_on: "2026-09-26", due: false, open_session: 8 })]);
  api.reconcileMpesaSession.mockResolvedValue({ closed: true });
  render(<MpesaDashboardPage />);
  expect(await screen.findByText("Transactions this shift")).toBeInTheDocument();
  for (const hidden of ["Money in operation", "Current cash", "Current float", "Commission balance", "Commission this shift"]) expect(screen.queryByText(hidden)).toBeNull();
  expect(screen.queryByRole("button", { name: "Correct money in operation" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Float top-up" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Cash rebalance" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Record commission balance" })).toBeNull();
  expect(api.getPastMpesaShifts).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Close & reconcile shift" }));
  expect(screen.queryByText(/counted vs expected/)).toBeNull();
  expect(screen.getByText(/the business owner checks your count/)).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Float on the line"), { target: { value: "7000" } });
  fireEvent.change(screen.getByLabelText("Commission balance (KSh)"), { target: { value: "1250" } });
  expect(screen.queryByText(/read vs expected/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Close shift" }));
  await waitFor(() => expect(api.reconcileMpesaSession).toHaveBeenCalledWith(8, expect.objectContaining({ actual_float: "7000", reason: "", commission_balance: "1250" })));
});

it("never offers an employee the opening form: the owner opens the business's one shift", async () => {
  api.getMpesaDashboard.mockResolvedValue({ employee: true, session: null, transaction_count: 0, sources: [] });
  api.getMpesaOutlets.mockResolvedValue([outlet(1, "Main till", { updated_on: "2026-09-26", due: false, open_session: null })]);
  render(<MpesaDashboardPage />);
  expect(await screen.findByText(/No shift is open. The business owner opens the day's shift from 6 am/)).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Open today's M-Pesa shift" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Open shift" })).toBeNull();
});

it("lets the owner check the money any time, comparing the total, and lists the shift's checks", async () => {
  const opened = new Date().toISOString();
  api.getMpesaDashboard.mockResolvedValue({ ...dashboard, cash: "3000", float: "7000", in_operation: { total: 10000, opening: 10000 },
    session: { id: 9, opened_at: opened, runs_until: "2999-01-02", overdue: false, money_check_due: null,
      money_checks: [{ id: 1, counted_at: opened, surprise: false, counted_by: "Jane", total: "9900", expected_total: "10000", difference: "-100", split_off: "0", reason: "short" }] } });
  render(<MpesaDashboardPage />);
  const list = (await screen.findByRole("heading", { name: "Money checks this shift" })).closest("section");
  expect(list).toHaveTextContent("-100");
  expect(screen.getByText(/Close it by 11 pm/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Check money now" }));
  fireEvent.change(screen.getByLabelText("Float on the line"), { target: { value: "10000" } });
  // No cash counted but 10,000 of float: the total agrees with the records, the split does not.
  expect(screen.queryByLabelText(/Reason for the difference/)).toBeNull();
  expect(screen.getByText(/split differently from the records/)).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Float on the line"), { target: { value: "9000" } });
  expect(screen.getByText(/Money in operation: counted vs records/).nextSibling).toHaveTextContent("-1,000");
  expect(screen.getByLabelText(/Reason for the difference/)).toBeInTheDocument();
});

it("asks for the day's shift to be closed once 11 pm has passed, before anything more is recorded", async () => {
  api.getMpesaDashboard.mockResolvedValue({ ...dashboard, session: { id: 9, opened_at: "2026-11-16T05:00:00Z", runs_until: "2026-11-16", overdue: true, money_checks: [] } });
  render(<MpesaDashboardPage />);
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("This shift ended at 11 pm on Monday");
  expect(alert).toHaveTextContent("Nothing more can be recorded on it");
});

it("a float top-up asks for its transaction cost, 50 unless changed, and the list shows it", async () => {
  api.getMpesaDashboard.mockResolvedValue({ ...dashboard, session: { id: 5, outlet: 1, opening_cash: "23975", opening_float: "8772" },
    cash: "23975.00", float: "8772.00", in_operation: { total: 32747, opening: 32747 } });
  api.getMpesaTransactions.mockResolvedValue([{ id: 9, session: 5, transaction_type: "FLOAT_TOPUP", amount: "20000.00", cash_delta: "-20000.00",
    float_delta: "20000.00", transaction_cost: "50.00", internal_reference: "MPA-9", occurred_at: "2026-12-17T07:00:00Z" }]);
  api.postMpesaTransaction.mockResolvedValue({});
  alerts.askForm.mockResolvedValue({ source: "DRAWER", amount: "20000", cost: "100", already: "NO", reference: "", notes: "" });
  render(<MpesaDashboardPage />);
  fireEvent.click(await screen.findByRole("button", { name: "Float top-up" }));
  await waitFor(() => expect(api.postMpesaTransaction).toHaveBeenCalledWith(expect.objectContaining({
    transaction_type: "FLOAT_TOPUP", amount: "20000", paid_by: "DRAWER", transaction_cost: "100" })));
  expect(alerts.askForm.mock.lastCall[0].fields.find((field) => field.name === "cost")).toMatchObject({ value: "50", type: "number" });
  expect(await screen.findByText(/\+ 50(\.00)? transaction cost/)).toBeInTheDocument();
});

it("lets transactions wait for their notes, takes them, and closes from the running count", async () => {
  const item = { ids: [9], type: "CUSTOMER_DEPOSIT", amount: "500.00", cash: "500.00", occurred_at: "2026-12-17T07:00:00Z" };
  const drawer = { count: { 1000: 1, 500: 0, 200: 0, 100: 0, 50: 0, coins: "0.00" }, total: "1000.00", expected: "1500.00", difference: "0", pending: [item], differences: [] };
  api.getMpesaDashboard.mockResolvedValue({ ...dashboard, drawer, session: { id: 5, outlet: 1, opening_cash: "1000", opening_float: "20000" },
    cash: "1500.00", float: "19500.00", in_operation: { total: 21000, opening: 21000 } });
  api.saveMpesaNotes.mockResolvedValue({ ...drawer, count: { ...drawer.count, 500: 1 }, total: "1500.00", pending: [] });
  render(<MpesaDashboardPage />);
  expect(await screen.findByText(/Carry on, and enter the notes together/)).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Which notes came in?" })).toBeNull();
  fireEvent.click(screen.getAllByRole("button", { name: "Enter notes" })[0]);
  fireEvent.click(screen.getByRole("button", { name: "One 500 note more in" }));
  fireEvent.click(screen.getByRole("button", { name: "Save notes" }));
  await waitFor(() => expect(api.saveMpesaNotes).toHaveBeenCalledWith(5, expect.objectContaining({ transactions: [9] })));
  expect(await screen.findByText("✓ matches the records")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /Close & reconcile shift/ }));
  expect(screen.getByLabelText("Number of 500 notes")).toHaveValue(1);
});

it("keeps the closing count when a refresh fails while the money is being counted", async () => {
  api.getMpesaDashboard.mockResolvedValue({ ...dashboard, session: { id: 8, opened_at: new Date().toISOString() }, cash: "1000", float: "1000" });
  render(<MpesaDashboardPage />);
  fireEvent.click(await screen.findByRole("button", { name: /Close & reconcile shift/ }));
  fireEvent.change(screen.getByLabelText(/Float on the line/), { target: { value: "4321" } });
  const reads = api.getMpesaDashboard.mock.calls.length;
  api.getMpesaDashboard.mockRejectedValueOnce(new Error("Can't reach the server."));
  fireEvent(window, new Event("focus"));
  await waitFor(() => expect(api.getMpesaDashboard.mock.calls.length).toBe(reads + 1));
  await new Promise((resolve) => setTimeout(resolve, 0));
  expect(screen.getByLabelText(/Float on the line/)).toHaveValue(4321);
});
