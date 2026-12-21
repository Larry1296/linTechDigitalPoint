import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
const auth = vi.hoisted(() => ({ organization: undefined }));
vi.mock("../../core/api/client", () => ({ api: vi.fn() }));
vi.mock("../../core/ui/alerts", () => ({ confirmAction: vi.fn(async () => true), askForm: vi.fn(async () => ({ reason: "Entered twice" })) }));
vi.mock("../../core/auth/AuthContext", () => ({ useAuth: () => ({ user: { organization: auth.organization, permissions: [
  "accounting.view_investment", "accounting.add_investment", "accounting.add_investmentmovement", "accounting.reverse_cashentry"] } }) }));
import { api } from "../../core/api/client";
import { businessInterestSoFar, InvestmentsPage } from "./InvestmentsPage";

const LOW = { code: "MMF", label: "Money market fund", risk: 1, risk_label: "Low", risk_note: "Short-term loans to the government and banks." };
const mmf = { id: 3, name: "Sanlam MMF", account_number: "MMF-0042", notes: "", value: "20150.00", put_in: "20000.00", taken_out: "0.00",
  from_shop: "0.00", from_owner: "20000.00", invested: "20000.00",
  shop_interest: "0.00", owner_interest: "150.00", shop_value: "0.00", owner_value: "20150.00",
  interest: "150.00", fees: "0.00", tax_rate: "15.00", check_due: false, kind: LOW,
  current_rate: { month: "2026-10-01", label: "October 2026", annual_rate: "12.000", statement_balance: null, recorded_on: "2026-10-01", recorded_by: "Owner" },
  rates: [{ month: "2026-10-01", label: "October 2026", annual_rate: "12.000", statement_balance: null, recorded_on: "2026-10-01", recorded_by: "Owner" }],
  estimate: { since: "2026-09-30", days: 2, rate: "12.000", gross: "13.25", tax: "1.99", net: "11.26", value: "20161.26" },
  daily: [{ date: "2026-10-02", rate: "12.000", invested: "19000.00", moved: "0.00", interest: "5.63", statement: false, interest_so_far: "1161.26", value: "20161.26" },
    { date: "2026-10-01", rate: "12.000", invested: "19000.00", moved: "-1000.00", interest: "5.63", statement: false, interest_so_far: "1155.63", value: "20155.63" },
    { date: "2026-09-01", rate: "12.000", invested: "20000.00", moved: "20000.00", interest: "0.00", statement: false, interest_so_far: "0.00", value: "20000.00" }], fund: null,
  statements: [{ id: 8, date: "2026-09-30", label: "September 2026", since: "2026-09-01", statement_balance: "20150.00", predicted: "167.67", actual: "150.00", difference: "-17.67" }],
  earning: { balance: "20161.26", annual_rate: "12.000", estimated_balance: true, day: { gross: "6.63", tax: "0.99", net: "5.64" },
    month: { gross: "201.61", tax: "30.24", net: "171.37" }, year: { gross: "2554.10", tax: "383.12", net: "2170.98" } }, movements: [
    { id: 8, kind: "INTEREST", amount: "150.00", occurred_on: "2026-09-30", source: "", reference: "", note: "", statement_balance: "20150.00", reversed_at: null },
    { id: 9, kind: "WITHDRAWAL", amount: "5000.00", occurred_on: "2026-09-20", source: "OWNER", reference: "INV-77", note: "", statement_balance: null, reversed_at: null,
      purchase: { id: 4, receipt_number: "INV-77", supplier: "Phone Hub" } },
    { id: 7, kind: "DEPOSIT", amount: "20000.00", occurred_on: "2026-09-01", source: "OWNER", reference: "", note: "", statement_balance: null, reversed_at: null }] };

const KINDS = [LOW, { code: "SACCO", label: "Sacco deposits", risk: 2, risk_label: "Low to medium", risk_note: "Depends on how the Sacco is managed." }];
const FUNDS = [{ code: "CIC_MMF_KES", name: "CIC Money Market Fund (KES)", short: "CIC", kind: LOW, annual_rate: "8.120" },
  { code: "KCB_MMF_KES", name: "KCB Money Market Fund (KES)", short: "KCB", kind: LOW, annual_rate: null }];
const listing = (investment) => ({ investments: [{ ...investment, shop_value: "12150.00", owner_value: "8000.00" }], owner_value: "8000.00", from_shop: "0.00", from_owner: "20000.00", invested: "20000.00",
    shop_value: "12150.00", shop_interest: "0.00", owner_interest: "150.00", total_value: "20150.00", worth_today: investment.estimate?.value ?? "20150.00", interest_earned: "150.00", estimated_interest: "11.26", this_month: "October 2026",
    funds: FUNDS, kinds: KINDS, earning: { day: investment.earning?.day.net ?? "0", month: investment.earning?.month.net ?? "0", year: investment.earning?.year.net ?? "0" } });
beforeEach(() => {
  vi.clearAllMocks();
  auth.organization = undefined;
  api.mockImplementation(async (path, options) => (options?.method === "POST" ? {} : listing(mmf)));
});

it("shows what the MMF holds, what went in and the interest, with dated history", async () => {
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const card = (await screen.findByRole("heading", { name: "Sanlam MMF" })).closest("li");
  expect(screen.getByText(/The business's account holds the business's money/)).toBeInTheDocument();
  // Whose the money is: the business's (put in from its places, plus all the interest) and the owner's own.
  expect(screen.getByText("The business's money in investments").nextSibling).toHaveTextContent("KSh 12,150");
  expect(screen.getByText("Your own money").nextSibling).toHaveTextContent("KSh 8,000");
  const metrics = screen.getByText("Total invested", { selector: ".investMetrics span" }).closest("div");
  expect(within(metrics).getByText("Total invested").nextSibling).toHaveTextContent("KSh 20,150");  // interest left in is invested too
  expect(metrics).toHaveTextContent("KSh 20,000 put in + KSh 150 interest");
  // No business share of interest: all of it is the business's profit.
  expect(screen.queryByText("From the shop")).toBeNull();
  expect(screen.queryByText(/Business's share of interest|Business's money in/)).toBeNull();
  // The top row is only the four figures that matter; interest and earnings are in the card and the analysis.
  expect(screen.queryByText("Interest earned (after fees)")).toBeNull();
  expect(screen.queryByText("Earning now, after tax")).toBeNull();
  expect(within(card).getByText("Total invested").nextSibling).toHaveTextContent("KSh 20,150");
  expect(within(card).queryByText("Recorded value")).not.toBeInTheDocument();
  expect(within(card).getByText("Whose it is").nextSibling).toHaveTextContent("Business KSh 12,150 · Your own KSh 8,000");
  expect(within(card).getByText("Interest earned").nextSibling).toHaveTextContent("KSh 150");
  const rows = within(within(card).getByRole("table", { name: "History" })).getAllByRole("row");
  expect(rows[1]).toHaveTextContent("Interest");
  expect(rows[2]).toHaveTextContent("Taken out · paid for stock INV-77 (Phone Hub)");
  expect(rows[2]).toHaveTextContent("Me");
  expect(rows[3]).toHaveTextContent("Put in");
  expect(rows[3]).toHaveTextContent("My own money");
  // Only money put in as the owner's own can be marked as the business's.
  expect(within(rows[3]).getByRole("button", { name: "It was the business's money" })).toBeInTheDocument();
  expect(within(rows[2]).queryByRole("button", { name: "It was the business's money" })).toBeNull();
});

it("shows each part's money with its cost of goods and profit, and what made the profit", async () => {
  const breakdown = { parts: [
    { unit: "SHOP", label: "Shop sales", amount: "10000.00", cost: "6000.00", profit: "4000.00", margin: "40.0", made_title: "Goods sold since the start",
      made: [{ name: "Padlock", quantity: "2.000", sold: "1000.00", cost: "400.00", profit: "600.00" }] },
    { unit: "CYBER", label: "Cyber and services", amount: "1500.00", cost: "0.00", profit: "1500.00", margin: "100.0", made_title: "Services done since the start",
      made: [{ name: "Printing", quantity: "79.000", sold: "815.00", cost: "0.00", profit: "815.00" }] },
    { unit: "MPESA", label: "M-Pesa commission", amount: "500.00", cost: "0", profit: "500.00", margin: "100.0", made_title: "Commission Safaricom paid, by month",
      made: [{ name: "October 2026", profit: "500.00" }] }],
    interest: "150.00", interest_made: [{ name: "October 2026 · CIC MMF", profit: "150.00" }] };
  api.mockImplementation(async () => ({ ...listing(mmf), business_breakdown: breakdown }));
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const panel = await screen.findByRole("region", { name: "Where the business's money came from" });
  expect(panel).toHaveTextContent("KSh 12,150");
  const part = (name) => within(panel).getByRole("heading", { name }).closest("article");
  expect(part("Shop sales")).toHaveTextContent("Shop salesKSh 10,000Cost of goodsKSh 6,000Profit · 40%KSh 4,000");
  expect(part("Shop sales")).toHaveTextContent("Padlock2KSh 1,000KSh 400KSh 600");
  expect(part("Cyber and services")).toHaveTextContent("Printing");
  expect(part("M-Pesa commission")).toHaveTextContent("ProfitKSh 500");
  expect(part("M-Pesa commission")).toHaveTextContent("October 2026KSh 500");
  expect(part("Interest earned")).toHaveTextContent("October 2026 · CIC MMFKSh 150");
});

it("shows under Interest earned what the business's money has earned so far this month, as an estimate", () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-11T10:00:00"));
  try {
    const business = { id: 4, value: "41754.02", shop_value: "41754.02", fund: { short: "CIC" }, estimate: { since: "2026-11-30", net: "74.58" } };
    const own = { id: 2, value: "247683.37", shop_value: "0", estimate: { since: "2026-11-30", net: "551.41" } };
    expect(businessInterestSoFar([business, own])).toEqual({ amount: 74.58, label: "December so far", paid: "CIC pays it on 31 Dec" });
    // Half of an account the business's money: half its estimate.
    expect(businessInterestSoFar([{ ...business, shop_value: "20877.01" }]).amount).toBe(37.29);
    expect(businessInterestSoFar([{ ...business, estimate: { since: "2026-10-31", net: "200" } }]).label).toBe("Since 31 Oct 2026");
    expect(businessInterestSoFar([own])).toBeNull();
  } finally {
    vi.useRealTimers();
  }
});

it("marks money first recorded as the owner's own as the business's, from the place it came from", async () => {
  const { askForm } = await import("../../core/ui/alerts");
  askForm.mockResolvedValueOnce({ place: "MPESA", amount: "15000" });
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const card = (await screen.findByRole("heading", { name: "Sanlam MMF" })).closest("li");
  await act(async () => { fireEvent.click(within(card).getByRole("button", { name: "It was the business's money" })); });
  const [path, options] = api.mock.calls.find(([p]) => p.endsWith("/business/"));
  expect(path).toMatch(/\/api\/v1\/accounting\/investments\/movements\/\d+\/business\//);
  expect(JSON.parse(options.body)).toEqual({ place: "MPESA", amount: "15000" });
});

const WAITING = [{ key: "MPESA", method: "MPESA", label: "Lipa na M-Pesa till", expected: "0.00" }, { key: "CASH", method: "CASH", label: "Cash in the drawer", expected: "540.00" }];
const twoAccounts = () => {
  const own = { ...mmf, id: 5, name: "My CIC", holder: "OWN", movements: [] };
  api.mockImplementation(async (path, options) => {
    if (options?.method === "POST") return {};
    const listed = listing(mmf);
    return { ...listed, investments: [{ ...listed.investments[0], holder: "BUSINESS" }, own], business_places: WAITING };
  });
};
const sent = () => api.mock.calls.filter(([p, o]) => /\/move\/$/.test(p) && o?.method === "POST").map(([p, o]) => [p, JSON.parse(o.body)]);

it("adding money asks which account and whether the business's money not invested yet is in the amount", async () => {
  twoAccounts();
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  fireEvent.click((await screen.findAllByRole("button", { name: "Add money" }))[0]);  // the one at the top
  const form = screen.getByRole("form", { name: "Add money" });
  // Nothing is chosen for you: the account and the answer are both asked.
  expect(within(form).getByLabelText(/Sanlam MMF · the business's account/)).not.toBeChecked();
  expect(within(form).getByLabelText(/My CIC · your own account/)).not.toBeChecked();
  expect(form).toHaveTextContent("Sold and not invested yet: KSh 540 (cash in the drawer KSh 540).");
  fireEvent.click(within(form).getByLabelText(/My CIC · your own account/));
  fireEvent.click(within(form).getByLabelText(/Yes, the KSh 540 is in it/));
  expect(within(form).getByLabelText(/Amount/)).toHaveValue(540);
  // Less was sent: the owner says the rest is still in the drawer, or it cannot be recorded.
  fireEvent.change(within(form).getByLabelText(/Amount/), { target: { value: "500" } });
  expect(within(form).getByLabelText(/The other KSh 40 was not sent/)).toBeRequired();
  expect(form).toHaveTextContent("KSh 500 of the business's money, taken by you, goes into My CIC; KSh 40 stays not invested yet.");
  fireEvent.change(within(form).getByLabelText(/Amount/), { target: { value: "1100" } });
  expect(form).toHaveTextContent("KSh 540 the business's money, taken by you + KSh 560 your own money = KSh 1,100, all your own money in My CIC.");
  await act(async () => { fireEvent.click(within(form).getByRole("button", { name: "Record money added" })); });
  expect(sent()).toEqual([["/api/v1/accounting/investments/5/move/", expect.objectContaining({ kind: "DEPOSIT", amount: "1100", source: "OWNER", with_business: true })]]);
});

it("the business's money in the amount goes into the business's account as the business's; without it, it is your own put in", async () => {
  twoAccounts();
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: "Add money" }));
  let form = screen.getByRole("form", { name: "Add money" });
  fireEvent.click(within(form).getByLabelText(/Sanlam MMF · the business's account/));
  fireEvent.click(within(form).getByLabelText(/Yes, the KSh 540 is in it/));
  expect(form).toHaveTextContent("KSh 540 the business's money = KSh 540, all the business's money in Sanlam MMF.");
  await act(async () => { fireEvent.click(within(form).getByRole("button", { name: "Record money added" })); });
  expect(sent()[0]).toEqual(["/api/v1/accounting/investments/3/move/", expect.objectContaining({ amount: "540", source: "CAPITAL", with_business: true })]);
  fireEvent.click(await screen.findByRole("button", { name: "Add money" }));
  form = screen.getByRole("form", { name: "Add money" });
  fireEvent.click(within(form).getByLabelText(/Sanlam MMF · the business's account/));
  fireEvent.click(within(form).getByLabelText(/No, it is all my own money/));
  fireEvent.change(within(form).getByLabelText(/Amount/), { target: { value: "900000" } });
  expect(form).toHaveTextContent("The KSh 540 stays not invested yet.");
  await act(async () => { fireEvent.click(within(form).getByRole("button", { name: "Record money added" })); });
  expect(sent()[1]).toEqual(["/api/v1/accounting/investments/3/move/", expect.objectContaining({ amount: "900000", source: "CAPITAL", with_business: false })]);
});

it("takes out the business's money back to a place, or the owner's own back to them, up to what each holds", async () => {
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const card = (await screen.findByRole("heading", { name: "Sanlam MMF" })).closest("li");
  // Each account only switches money to another; adding and taking out are the page's own two buttons.
  expect(within(card).queryByRole("button", { name: "Add money" })).not.toBeInTheDocument();
  expect(within(card).queryByRole("button", { name: "Take money out" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Take money out" }));
  const form = screen.getByRole("form", { name: "Take money out" });
  expect(screen.getByLabelText(/Sanlam MMF · the business's account/)).toBeChecked();  // the only account holding money
  expect(within(form).getByLabelText(/To spend in the business/)).toBeChecked();
  expect(within(form).getByLabelText(/Amount/)).toHaveValue(12150);
  fireEvent.click(within(form).getByLabelText(/Nothing in the business changes/));
  expect(within(form).getByLabelText(/Amount/)).toHaveValue(8000);
  fireEvent.change(within(form).getByLabelText(/Amount/), { target: { value: "1000" } });
  // It must say how: nothing is sent until standard or instant is chosen.
  await act(async () => { fireEvent.click(within(form).getByRole("button", { name: "Record money taken out" })); });
  expect(api.mock.calls.find(([p]) => p === "/api/v1/accounting/investments/3/move/")).toBeUndefined();
  fireEvent.click(within(form).getByLabelText(/Instant/));
  expect(within(form).getByLabelText(/^Charge/)).toHaveValue(100);
  await act(async () => { fireEvent.click(within(form).getByRole("button", { name: "Record money taken out" })); });
  const [, options] = api.mock.calls.find(([p]) => p === "/api/v1/accounting/investments/3/move/");
  expect(JSON.parse(options.body)).toEqual(expect.objectContaining({ kind: "WITHDRAWAL", amount: "1000", source: "OWNER", speed: "INSTANT", charge: "100" }));
});

it("the business's money taken out can go to the owner themselves, keeping the amount typed", async () => {
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: "Take money out" }));
  const form = screen.getByRole("form", { name: "Take money out" });
  fireEvent.change(within(form).getByLabelText(/Amount/), { target: { value: "700" } });
  fireEvent.click(within(form).getByLabelText(/To me, for myself/));
  expect(within(form).getByLabelText(/Amount/)).toHaveValue(700);
  expect(within(form).queryByLabelText("Kept until spent in")).not.toBeInTheDocument();
  expect(within(form).queryByLabelText(/M-Pesa agency's float/)).not.toBeInTheDocument();  // no agency in this business
  fireEvent.click(within(form).getByLabelText(/Standard, to the bank/));
  await act(async () => { fireEvent.click(within(form).getByRole("button", { name: "Record money taken out" })); });
  expect(sent()).toEqual([["/api/v1/accounting/investments/3/move/", expect.objectContaining({ kind: "WITHDRAWAL", amount: "700", source: "TAKEN", speed: "STANDARD" })]]);
  expect(sent()[0][1].place).toBeUndefined();
});

it("a cost bigger than the money in hand opens Take money out with your own money going into the drawer", async () => {
  twoAccounts();
  render(<MemoryRouter initialEntries={["/admin/investments?take=3500.00&to=CASH&unit=SHOP&back=expenses"]}><InvestmentsPage /></MemoryRouter>);
  const form = await screen.findByRole("form", { name: "Take money out" });
  expect(screen.getByText(/To pay a cost:/).parentElement).toHaveTextContent("To pay a cost: KSh 3,500 into the cash drawer.");
  fireEvent.click(screen.getByLabelText(/Sanlam MMF · the business's account/));
  const again = screen.getByRole("form", { name: "Take money out" });
  // The business's account holds 12,150 of the business's money, enough for it: that money goes back to the drawer.
  expect(within(again).getByLabelText(/To spend in the business/)).toBeChecked();
  fireEvent.click(within(again).getByLabelText(/Into the business, to spend/));
  expect(within(again).getByLabelText(/Amount/)).toHaveValue(3500);
  expect(within(again).getByLabelText("Kept until spent in")).toHaveValue("CASH");
  fireEvent.click(within(again).getByLabelText(/Standard, to the bank/));
  await act(async () => { fireEvent.click(within(again).getByRole("button", { name: "Record money taken out" })); });
  expect(sent()).toEqual([["/api/v1/accounting/investments/3/move/", expect.objectContaining({ kind: "WITHDRAWAL", amount: "3500", source: "CAPITAL", place: "CASH", speed: "STANDARD" })]]);
  expect(await screen.findByRole("link", { name: "Back to expenses" })).toHaveAttribute("href", "/admin/expenses");
  void form;
});

it("money taken out can top up the M-Pesa agency's float at once, where there is an agency", async () => {
  const { MONEY_PARTS } = await import("../../core/organization/MoneyModeChoice");
  auth.organization = { enabled_modules: MONEY_PARTS.filter((p) => ["SHOP", "MPESA"].includes(p.key)).flatMap((p) => p.modules) };
  twoAccounts();
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: "Take money out" }));
  fireEvent.click(screen.getByLabelText(/Sanlam MMF · the business's account/));
  const form = screen.getByRole("form", { name: "Take money out" });
  fireEvent.click(within(form).getAllByLabelText(/Into the M-Pesa agency's float/)[1]);  // your own money's
  expect(within(form).queryByLabelText("Part")).not.toBeInTheDocument();
  fireEvent.click(within(form).getByLabelText(/Standard, to the phone/));
  expect(within(form).getByLabelText(/^Charge/)).toHaveValue(13);
  await act(async () => { fireEvent.click(within(form).getByRole("button", { name: "Record money taken out" })); });
  expect(sent()).toEqual([["/api/v1/accounting/investments/3/move/", expect.objectContaining({ kind: "WITHDRAWAL", source: "CAPITAL", place: "AGENCY_FLOAT", speed: "PHONE", charge: "13" })]]);
});

it("analyses the investments: interest each month with the money that earned it, and money taken out by how", async () => {
  const listed = listing(mmf);
  const fund = { ...listed.investments[0],
    daily: [
      { date: "2026-11-02", rate: "13", invested: "9900", moved: "-1100", interest: "3.53", statement: false, interest_so_far: "103.53", value: "10003.53" },
      { date: "2026-11-01", rate: "13", invested: "11000", moved: "0", interest: "4", statement: false, interest_so_far: "100", value: "11100" },
      { date: "2026-10-31", rate: "13", invested: "11000", moved: "0", interest: "96", statement: true, interest_so_far: "96", value: "11096" },
      { date: "2026-10-30", rate: "13", invested: "11000", moved: "11000", interest: "0", statement: false, interest_so_far: "0", value: "11000" }],
    movements: [
      { id: 1, kind: "DEPOSIT", amount: "11000", occurred_on: "2026-10-30" },
      { id: 2, kind: "INTEREST", amount: "96", occurred_on: "2026-10-31", statement_balance: "11096" },
      { id: 3, kind: "WITHDRAWAL", amount: "1000", occurred_on: "2026-11-02", speed: "INSTANT" },
      { id: 4, kind: "WITHDRAWAL", amount: "100", occurred_on: "2026-11-02", charge_of: 3 },
      { id: 5, kind: "WITHDRAWAL", amount: "500", occurred_on: "2026-10-30", speed: "STANDARD", reversed_at: "2026-10-30T10:00:00Z" }] };
  api.mockImplementation(async (path) => (path === "/api/v1/accounting/investments/" ? { ...listed, investments: [fund] } : {}));
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const analysis = (await screen.findByRole("heading", { name: "Analysis" })).closest("section");
  expect(within(analysis).getByRole("heading", { name: "Your money in the funds, day by day" })).toBeInTheDocument();
  expect(within(analysis).getByRole("heading", { name: "Interest earned each month" })).toBeInTheDocument();
  expect(within(analysis).getByRole("heading", { name: "Interest earned so far, day by day" })).toBeInTheDocument();
  expect(within(analysis).getByText("Withdrawal charges").nextSibling).toHaveTextContent("KSh 100");
  // This month: earned so far (3.53 + 4), plus each day left in November at today's balance and rate, after tax.
  const daily = 10003.53 * 13 / 100 / 365 * 0.85;  // 3.03 a day
  expect(within(analysis).getByText("Interest this month").nextSibling).toHaveTextContent(`KSh ${Math.round((7.53 + daily * 28) * 100) / 100}`);
  expect(within(analysis).getByText("Interest this month").parentElement).toHaveTextContent("KSh 7.53 so far + KSh 3.03 a day for 28 more days, if the money stays");
  expect(analysis).toHaveTextContent("Instant: 1 time, KSh 1,000, plus KSh 100 in charges");
  expect(analysis).toHaveTextContent("Standard (to the bank): 0 times");  // the undone one does not count
  const months = within(analysis).getByRole("table", { name: "Interest earned each month and the money that earned it" });
  const [, november, october] = within(months).getAllByRole("row");
  expect(october).toHaveTextContent("October 2026");
  expect(october).toHaveTextContent("statement");
  expect(within(october).getAllByRole("cell")[1]).toHaveTextContent("KSh 96");
  expect(november).toHaveTextContent("estimate");
  expect(within(november).getAllByRole("cell")[6]).toHaveTextContent("KSh 100");  // the charge
  // A past month opens day by day.
  fireEvent.click(within(october).getByRole("button", { name: "October 2026" }));
  expect(within(analysis).getByRole("table", { name: "Interest each day in October 2026" })).toHaveTextContent("KSh 96");
});

it("records a statement balance and can undo a mistake", async () => {
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const card = (await screen.findByRole("heading", { name: "Sanlam MMF" })).closest("li");
  fireEvent.click(within(card).getByRole("button", { name: "Update from statement" }));
  const form = within(card).getByRole("form", { name: "Record statement balance" });
  fireEvent.change(within(form).getByLabelText(/^Balance \(/), { target: { value: "20300" } });
  await act(async () => { fireEvent.click(within(form).getByRole("button", { name: "Record statement" })); });
  expect(JSON.parse(api.mock.calls.find(([p]) => p === "/api/v1/accounting/investments/3/statement/")[1].body)).toEqual(expect.objectContaining({ balance: "20300" }));
  await act(async () => { fireEvent.click(within(card).getAllByRole("button", { name: "Undo" })[0]); });
  expect(JSON.parse(api.mock.calls.find(([p]) => p === "/api/v1/accounting/investments/movements/8/undo/")[1].body)).toEqual({ reason: "Entered twice" });
});

it("compares a statement with what was held on its date, or takes the interest for a month", async () => {
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const card = (await screen.findByRole("heading", { name: "Sanlam MMF" })).closest("li");
  fireEvent.click(within(card).getByRole("button", { name: "Update from statement" }));
  const form = within(card).getByRole("form", { name: "Record statement balance" });
  // On 25 Sep the account held 20,000 put in, less 5,000 taken out on the 20th; later interest is left out.
  fireEvent.change(within(form).getByLabelText(/Statement date/), { target: { value: "2026-09-25" } });
  expect(form.textContent).toMatch(/Expected on Sep 25, 2026: \S+ 15,000\./);
  fireEvent.click(within(form).getByLabelText(/Interest for a month/));
  fireEvent.change(within(form).getByLabelText(/Interest after tax/), { target: { value: "412.50" } });
  fireEvent.change(within(form).getByLabelText(/^Month/), { target: { value: "2026-09" } });
  await act(async () => { fireEvent.click(within(form).getByRole("button", { name: "Record statement" })); });
  const body = JSON.parse(api.mock.calls.find(([p]) => p === "/api/v1/accounting/investments/3/statement/")[1].body);
  expect(body).toEqual(expect.objectContaining({ interest: "412.50", occurred_on: "2026-09-30" }));
  expect(body.balance).toBeUndefined();
});

it("folds undone entries away so the history reads like the statement", async () => {
  const undone = { id: 99, kind: "DEPOSIT", amount: "1000.00", occurred_on: "2026-09-30", source: "OWNER", reference: "", note: "", statement_balance: null,
    reversed_at: "2026-10-01T09:00:00Z", reverse_reason: "Not on the statement" };
  api.mockImplementation(async (path, options) => (options?.method === "POST" ? {} : listing({ ...mmf, movements: [undone, ...mmf.movements] })));
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const card = (await screen.findByRole("heading", { name: "Sanlam MMF" })).closest("li");
  const table = within(card).getByRole("table", { name: "History" });
  expect(within(table).queryByText(/Not on the statement/)).toBeNull();
  fireEvent.click(within(card).getByRole("button", { name: "Show undone entries (1)" }));
  expect(within(table).getByText(/undone \(Not on the statement\)/)).toBeInTheDocument();
  fireEvent.click(within(card).getByRole("button", { name: "Hide undone entries" }));
  expect(within(table).queryByText(/Not on the statement/)).toBeNull();
});

it("shows money marked as the business's as one line that does not change the total", async () => {
  const pair = [
    { id: 51, kind: "DEPOSIT", amount: "1848.00", whose: "BUSINESS", occurred_on: "2026-10-02", source: "BANK", reference: "", note: "", statement_balance: null, reversed_at: null, switch: "business" },
    { id: 52, kind: "WITHDRAWAL", amount: "1848.00", whose: "OWNER", occurred_on: "2026-10-02", source: "OWNER", reference: "", note: "", statement_balance: null, reversed_at: null, switch: "own" }];
  api.mockImplementation(async (path, options) => (options?.method === "POST" ? {} : listing({ ...mmf, movements: [...pair, ...mmf.movements] })));
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const card = (await screen.findByRole("heading", { name: "Sanlam MMF" })).closest("li");
  const rows = within(within(card).getByRole("table", { name: "History" })).getAllByRole("row").slice(1);
  expect(rows).toHaveLength(mmf.movements.length + 1);
  expect(rows[0]).toHaveTextContent("Marked as the business's money");
  expect(rows[0]).toHaveTextContent("already in it");
  expect(rows[0]).toHaveTextContent("Business · bank");  // the place on a small line under "Business"
});

it("removes an investment recorded by mistake, undoing everything in it", async () => {
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const card = (await screen.findByRole("heading", { name: "Sanlam MMF" })).closest("li");
  await act(async () => { fireEvent.click(within(card).getByRole("button", { name: "Remove this investment" })); });
  const [, options] = api.mock.calls.find(([p]) => p === "/api/v1/accounting/investments/3/remove/");
  expect(JSON.parse(options.body)).toEqual({ reason: "Entered twice" });
});

it("shows the rate, the interest estimated since the statement and what the money earns a day, a month and a year", async () => {
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const card = (await screen.findByRole("heading", { name: "Sanlam MMF" })).closest("li");
  expect(within(card).getByText("12% a year · October 2026")).toBeInTheDocument();
  expect(within(card).getByText("Since the statement").nextSibling).toHaveTextContent("+ KSh 11.26 estimated, after tax");
  expect(within(card).getByText("Worth today", { selector: "dt" }).nextSibling).toHaveTextContent("KSh 20,161.26");
  const earns = within(card).getByRole("region", { name: "What Sanlam MMF earns" });
  expect(earns).toHaveTextContent("At 12% a year it earns, after tax:");
  expect(within(earns).getByText("A day").nextSibling).toHaveTextContent("KSh 5.64KSh 6.63 before tax");
  expect(within(earns).getByText("A month").nextSibling).toHaveTextContent("KSh 171.37");
  expect(within(earns).getByText("A year").nextSibling).toHaveTextContent("KSh 2,170.98");
  expect(screen.getByText("Worth today", { selector: ".investMetrics span" }).nextSibling).toHaveTextContent("KSh 20,161.26");
  const daily = within(card).getByText(/^Day by day/).closest("details");
  expect(daily).toHaveTextContent(/Day by day since .+: KSh 19,000 invested, worth KSh 20,161.26 today/);
  const rows = within(daily).getAllByRole("row");
  expect(rows[1]).toHaveTextContent(/KSh 19,000.*\+ KSh 5.63.*KSh 1,161.26.*KSh 20,161.26/);
  expect(rows[2]).toHaveTextContent("KSh 19,000 · − KSh 1,000 taken out");
  expect(rows[3]).toHaveTextContent("KSh 20,000 · + KSh 20,000 put in");
  expect(within(card).getByText(/entered by hand/)).toBeInTheDocument();
  expect(screen.queryByRole("status", { name: "Monthly check due" })).toBeNull();
});

it("prompts for the monthly check and records the rate with the statement balance", async () => {
  api.mockImplementation(async (path, options) => (options?.method === "POST" ? {} : listing({ ...mmf, check_due: true })));
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const banner = await screen.findByRole("status", { name: "Monthly check due" });
  expect(banner).toHaveTextContent("Monthly check due for October 2026");
  fireEvent.click(within(banner).getByRole("button", { name: "Do the check" }));
  const form = screen.getByRole("form", { name: "Monthly check" });
  expect(within(form).getByLabelText(/Yearly rate/)).toHaveValue(12);
  expect(within(form).getByLabelText(/^Balance/)).toHaveAttribute("placeholder", "Optional · about 20,161.26");
  fireEvent.change(within(form).getByLabelText(/Yearly rate/), { target: { value: "12.5" } });
  fireEvent.change(within(form).getByLabelText(/^Balance/), { target: { value: "20170" } });
  await act(async () => { fireEvent.click(within(form).getByRole("button", { name: "Record monthly check" })); });
  const [, options] = api.mock.calls.find(([p]) => p === "/api/v1/accounting/investments/3/monthly/");
  expect(JSON.parse(options.body)).toEqual(expect.objectContaining({ annual_rate: "12.5", balance: "20170" }));
});

it("works out what an amount could earn, starting from the latest rate", async () => {
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const calculator = await screen.findByRole("region", { name: "What could it earn?" });
  expect(within(calculator).getByLabelText("Yearly rate (%)")).toHaveValue(12);
  fireEvent.change(within(calculator).getByLabelText(/Amount to invest/), { target: { value: "100000" } });
  fireEvent.change(within(calculator).getByLabelText("For how long"), { target: { value: "1" } });
  expect(within(calculator).getByText("Interest after tax").nextSibling).toHaveTextContent("KSh 850");
  expect(within(calculator).getByText("Balance at the end").nextSibling).toHaveTextContent("KSh 100,850");
  expect(api.mock.calls.filter(([, o]) => o?.method === "POST")).toHaveLength(0);  // nothing is saved
});

const cic = { ...mmf, id: 4, name: "CIC MMF", check_due: false, estimate: null,
  earning: { balance: "20150.00", annual_rate: "8.120", estimated_balance: false, day: { gross: "4.48", tax: "0.67", net: "3.81" },
    month: { gross: "136.35", tax: "20.45", net: "115.90" }, year: { gross: "1666.25", tax: "249.94", net: "1416.31" } },
  fund: { code: "CIC_MMF_KES", name: "CIC Money Market Fund (KES)", short: "CIC", annual_rate: "8.120", effective_annual_rate: "8.430",
    as_of: "2026-10-10", checked_on: "2026-10-10", next_check_on: "2026-10-20", source_url: "https://ke.cicinsurancegroup.com/investment/",
    fresh: true, can_check_now: false } };

it("follows CIC's published rate by itself, with no monthly rate check", async () => {
  api.mockImplementation(async (path, options) => (options?.method === "POST" ? {} : listing(cic)));
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const card = (await screen.findByRole("heading", { name: "CIC MMF" })).closest("li");
  expect(within(card).getByText("8.12% a year · CIC rate, automatic")).toBeInTheDocument();
  const source = within(card).getByText(/CIC's published rate/).closest("p");
  expect(source).toHaveTextContent("Rate: CIC's published rate, 8.12% a year (8.43% with monthly interest added), as of");
  expect(source).toHaveTextContent(/Checked .+; next check by .+\./);
  expect(within(card).queryByRole("button", { name: "Monthly check" })).toBeNull();
  expect(within(card).getByRole("button", { name: "Update from statement" })).toBeInTheDocument();
  expect(within(card).queryByRole("button", { name: /Check CIC's rate now/ })).toBeNull();  // the rate is current
  expect(within(screen.getByRole("region", { name: "What could it earn?" })).getByLabelText("Yearly rate (%)")).toHaveValue(8.12);
  await act(async () => { fireEvent.click(within(card).getByRole("button", { name: "Enter the rate myself instead" })); });
  expect(JSON.parse(api.mock.calls.find(([p]) => p === "/api/v1/accounting/investments/4/fund/")[1].body)).toEqual({ fund: "" });
});

const own = { ...cic, id: 4, name: "CIC MMF", holder: "OWN", fund_check: { checked_at: "2026-12-04T10:00:00Z", balance: "390014.01", gap: "0", since: 0, waiting: false } };
const shop = { ...cic, id: 5, name: "CIC MMF BUSINESS ACCOUNT", holder: "BUSINESS", fund_check: { checked_at: "2026-12-04T10:00:00Z", balance: "35674.00", gap: "0", since: 4, waiting: true } };
const both = { ...listing(cic), investments: [own, shop] };
const differ = { agrees: false, explain: true, warning: "", moves: [{ from: 5, from_name: shop.name, to: 4, to_name: own.name, amount: "1900.00" }], accounts: [
  { investment: 4, name: own.name, holder: "OWN", shown: "391914.01", recorded: "390014.01", gap: "1900.00", interest: "0", left: "1900.00", recent: [] },
  { investment: 5, name: shop.name, holder: "BUSINESS", shown: "38874.00", recorded: "41877.00", gap: "-3003.00", interest: "0", left: "-3003.00",
    recent: [{ id: 208, kind: "DEPOSIT", amount: "2928.00", occurred_on: "2026-12-11" }] }] };
const WHY = "I sent 1,900 to my own account by mistake on Friday";
const openCheck = async () => {
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const reminder = await screen.findByRole("status", { name: "Check with CIC" });
  expect(reminder).toHaveTextContent("Money was recorded in CIC MMF BUSINESS ACCOUNT since the last check.");
  expect(screen.getAllByRole("button", { name: "Check with CIC" })).toHaveLength(1);
  fireEvent.click(within(reminder).getByRole("button", { name: "Check with CIC" }));
  const form = () => screen.getByRole("form", { name: "Check with CIC" });
  fireEvent.change(within(form()).getByLabelText("CIC MMF (KSh)"), { target: { value: "391914.01" } });
  fireEvent.change(within(form()).getByLabelText("CIC MMF BUSINESS ACCOUNT (KSh)"), { target: { value: "38874" } });
  await act(async () => { fireEvent.click(within(form()).getByRole("button", { name: "Compare" })); });
  return form;
};
const sentChecks = () => api.mock.calls.filter(([p]) => p === "/api/v1/accounting/investments/4/fund-check/").map(([, o]) => JSON.parse(o.body));

it("compares each account with its own balance in CIC's app and makes the app match once each difference is explained", async () => {
  api.mockImplementation(async (path, options) => (options?.method === "POST" ? differ : both));
  const form = await openCheck();
  expect(sentChecks()[0]).toEqual({ balances: { 4: "391914.01", 5: "38874" }, preview: true });
  expect(form()).toHaveTextContent("KSh 3,003.00 less");
  expect(form()).toHaveTextContent("Put in KSh 2,928.00");
  const save = within(form()).getByRole("button", { name: "Make the app match CIC" });
  expect(save).toBeDisabled();
  expect(within(form()).getByText(/Did KSh 1,900\.00 go into CIC MMF instead of CIC MMF BUSINESS ACCOUNT\?/)).toBeInTheDocument();
  fireEvent.click(within(form()).getByLabelText("Yes, CIC has it there"));
  expect(within(form()).getByText("CIC MMF BUSINESS ACCOUNT: CIC has KSh 1,103.00 less. What was it?")).toBeInTheDocument();
  fireEvent.click(within(form()).getByLabelText("It was not sent: it is in the cash drawer"));
  expect(save).toBeDisabled();  // not without an explanation
  fireEvent.change(within(form()).getByLabelText("Explain the difference"), { target: { value: WHY } });
  await act(async () => { fireEvent.click(save); });
  expect(sentChecks()[1]).toEqual(expect.objectContaining({ balances: { 4: "391914.01", 5: "38874" }, moved: true, answers: { 5: "CASH" }, explanation: WHY,
    recorded: { 4: "390014.01", 5: "41877.00" } }));
  const result = screen.getByRole("status", { name: "Result of the check with CIC" });
  expect(result).toHaveTextContent("The app now matches CIC");
  expect(result).toHaveTextContent("was KSh 3,003.00 less");
});

it("asks about each account's whole difference when no money went into the other, or leaves it for now", async () => {
  api.mockImplementation(async (path, options) => (options?.method === "POST" ? differ : both));
  const form = await openCheck();
  fireEvent.click(within(form()).getByLabelText("No, they are separate"));
  expect(within(form()).getByText("CIC MMF: CIC has KSh 1,900.00 more. What was it?")).toBeInTheDocument();
  expect(within(form()).getByText("CIC MMF BUSINESS ACCOUNT: CIC has KSh 3,003.00 less. What was it?")).toBeInTheDocument();
  const leave = within(form()).getByRole("button", { name: "Leave it for now" });
  expect(leave).toBeDisabled();  // leaving it needs the explanation too
  fireEvent.change(within(form()).getByLabelText("Explain the difference"), { target: { value: WHY } });
  await act(async () => { fireEvent.click(leave); });
  expect(sentChecks()[1]).toEqual(expect.objectContaining({ leave: true, explanation: WHY }));
  expect(screen.getByRole("status", { name: "Result of the check with CIC" })).toHaveTextContent("CIC and the app still differ");
});

it("asks for a surprise check, and lists the checks made with their explanations", async () => {
  const calm = { ...shop, fund_check: own.fund_check };
  const history = [{ id: 1, checked_at: "2026-12-12T14:18:00Z", surprise: true, checked_by: "Larry", settled: true, explanation: WHY,
    accounts: [{ investment: 4, name: own.name, shown: "391914.01", recorded: "390014.01", gap: "1900.00" }] }];
  api.mockImplementation(async () => ({ ...both, investments: [own, calm], fund_checks: [{ code: "CIC_MMF_KES", short: "CIC", surprise: true, history }] }));
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const reminder = await screen.findByRole("status", { name: "Check with CIC" });
  expect(reminder).toHaveTextContent("Surprise check: what does CIC show now?");
  const row = screen.getByText(WHY).closest("tr");
  expect(row).toHaveTextContent("surprise, Larry");
  expect(row).toHaveTextContent("CIC MMF: KSh 1,900.00 more");
  fireEvent.click(within(reminder).getByRole("button", { name: "Check with CIC" }));
  expect(screen.getByRole("heading", { name: "Surprise check with CIC" })).toBeInTheDocument();
});

it("keeps the check open with what was typed when a refresh fails", async () => {
  api.mockImplementation(async () => both);
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: "Check with CIC" }));
  fireEvent.change(screen.getByLabelText("CIC MMF (KSh)"), { target: { value: "391914.01" } });
  api.mockRejectedValue(new Error("No network"));
  const before = api.mock.calls.length;
  window.dispatchEvent(new Event("focus"));
  await vi.waitFor(() => expect(api.mock.calls.length).toBeGreaterThan(before));
  await act(async () => {});
  expect(screen.getByLabelText("CIC MMF (KSh)")).toHaveValue(391914.01);
});

it("has one check button for all the accounts", async () => {
  api.mockImplementation(async () => ({ ...both, investments: [own, { ...shop, fund_check: own.fund_check }] }));
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  expect(await screen.findAllByRole("button", { name: "Check with CIC" })).toHaveLength(1);
});

it("keeps the result on the screen until OK is clicked when every account agrees", async () => {
  api.mockImplementation(async (path, options) => (options?.method === "POST" ? { ...differ, agrees: true, explain: false, moves: [] } : both));
  await openCheck();
  expect(sentChecks()).toHaveLength(2);
  const result = screen.getByRole("status", { name: "Result of the check with CIC" });
  expect(result).toHaveTextContent("CIC and the app agree");
  expect(within(result).getByRole("row", { name: /CIC MMF BUSINESS ACCOUNT KSh 38,874\.00/ })).toBeInTheDocument();
  await act(async () => { fireEvent.click(within(result).getByRole("button", { name: "OK" })); });
  expect(screen.queryByRole("status", { name: "Result of the check with CIC" })).toBeNull();
});

it("starts a check of CIC's rate on request when it is missing", async () => {
  const waiting = { ...cic, earning: null, fund: { ...cic.fund, annual_rate: null, effective_annual_rate: null, as_of: null, checked_on: null,
    next_check_on: null, fresh: false, can_check_now: true } };
  api.mockImplementation(async (path, options) => (options?.method === "POST" ? { started: true, fund: waiting.fund } : listing(waiting)));
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const card = (await screen.findByRole("heading", { name: "CIC MMF" })).closest("li");
  expect(within(card).getByText(/The app is getting its current rate/)).toBeInTheDocument();
  await act(async () => { fireEvent.click(within(card).getByRole("button", { name: "Check CIC's rate now" })); });
  expect(api).toHaveBeenCalledWith("/api/v1/accounting/investments/funds/CIC_MMF_KES/check/", { method: "POST" });
  expect(within(card).getByRole("status")).toHaveTextContent("Checking CIC's current rate. It shows here in a minute or two.");
});

it("asks which account the money goes into, or a new one", async () => {
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  fireEvent.click((await screen.findAllByRole("button", { name: "Add money" }))[0]);  // the one at the top
  const form = screen.getByRole("form", { name: "Add money" });
  expect(within(form).getByLabelText(/Sanlam MMF · the business's account · KSh 20,161.26 now/)).not.toBeChecked();
  fireEvent.change(within(form).getByLabelText(/Amount/), { target: { value: "100" } });
  await act(async () => { fireEvent.submit(form); });
  expect(within(form).getByText("Choose the account the money goes into.")).toBeInTheDocument();
  fireEvent.click(within(form).getByRole("button", { name: "A new account" }));
  expect(screen.getByRole("form", { name: "New investment" })).toBeInTheDocument();
});

it("adds money to a new investment in a fund the app follows, its rate and risk shown", async () => {
  const kcb = { ...mmf, id: 11, name: "KCB MMF", movements: [], daily: [], estimate: null, earning: null };
  api.mockImplementation(async (path, options) => (options?.method === "POST" ? kcb : { ...listing(mmf), investments: [mmf, kcb] }));
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  fireEvent.click((await screen.findAllByRole("button", { name: "Add money" }))[0]);  // the one at the top
  fireEvent.click(within(screen.getByRole("form", { name: "Add money" })).getByRole("button", { name: "A new account" }));
  const form = screen.getByRole("form", { name: "New investment" });
  expect(within(form).getByRole("option", { name: "CIC Money Market Fund (KES) · 8.12% a year now" })).toBeInTheDocument();
  fireEvent.change(within(form).getByLabelText("Fund"), { target: { value: "KCB_MMF_KES" } });
  expect(within(form).getByLabelText("Account name")).toHaveValue("KCB MMF");
  expect(within(form).getByText(/Low risk/)).toBeInTheDocument();
  expect(within(form).getByText(/KCB's rate is read from its website/)).toBeInTheDocument();
  await act(async () => { fireEvent.click(within(form).getByRole("button", { name: "Next: the amount" })); });
  const [, options] = api.mock.calls.find(([p, o]) => p === "/api/v1/accounting/investments/" && o?.method === "POST");
  expect(JSON.parse(options.body)).toEqual(expect.objectContaining({ name: "KCB MMF", fund: "KCB_MMF_KES", kind: "MMF", annual_rate: null }));
  // The new account is chosen in Add money, ready for the amount.
  expect(within(screen.getByRole("form", { name: "Add money" })).getByLabelText(/KCB MMF · the business's account/)).toBeChecked();
});

it("shows the risk of another kind of account, chosen when it is added", async () => {
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: "Add investment account" }));
  const form = screen.getByRole("form", { name: "New investment" });
  fireEvent.change(within(form).getByLabelText("Kind"), { target: { value: "SACCO" } });
  expect(within(form).getByText(/Low to medium risk · 2 of 5/)).toBeInTheDocument();
});

it("suggests following CIC's rate when a new account is named after it", async () => {
  api.mockImplementation(async (path, options) => (options?.method === "POST" ? {} : listing(mmf)));
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: "Add investment account" }));
  const name = screen.getByLabelText("Account name");
  const rate = screen.getByLabelText("Fund");
  expect(rate).toHaveValue("");
  expect(within(screen.getByRole("form", { name: "New investment" })).getByLabelText(/Yearly rate/)).toBeInTheDocument();
  fireEvent.change(name, { target: { value: "CIC MMF" } });
  expect(rate).toHaveValue("CIC_MMF_KES");
  expect(within(screen.getByRole("form", { name: "New investment" })).queryByLabelText(/Yearly rate/)).toBeNull();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Add account" })); });
  const [, options] = api.mock.calls.find(([p, o]) => p === "/api/v1/accounting/investments/" && o?.method === "POST");
  expect(JSON.parse(options.body)).toEqual(expect.objectContaining({ name: "CIC MMF", fund: "CIC_MMF_KES", annual_rate: null }));
});

it("shows each statement next to the interest the app predicted for it", async () => {
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const card = (await screen.findByRole("heading", { name: "Sanlam MMF" })).closest("li");
  const table = within(card).getByRole("table", { name: "What the app predicted, next to what the statement showed" });
  const row = within(table).getAllByRole("row")[1];
  expect(row).toHaveTextContent("+ KSh 167.67");
  expect(row).toHaveTextContent("+ KSh 150");
  expect(row).toHaveTextContent("− KSh 17.67");
});

it("keeps the card short: only the latest five entries until all the history is asked for", async () => {
  const listed = listing(mmf);
  const movements = Array.from({ length: 8 }, (_, i) => ({ id: 100 + i, kind: "DEPOSIT", amount: "1000", occurred_on: `2026-10-${String(20 - i).padStart(2, "0")}`, source: "OWNER", whose: "OWNER" }));
  api.mockImplementation(async (path) => (path === "/api/v1/accounting/investments/" ? { ...listed, investments: [{ ...listed.investments[0], movements }] } : {}));
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const card = (await screen.findByRole("heading", { name: "Sanlam MMF" })).closest("li");
  const history = within(card).getByRole("table", { name: "History" });
  expect(within(history).getAllByRole("row")).toHaveLength(6);  // the header and five entries
  fireEvent.click(within(card).getByRole("button", { name: "Show all history (8)" }));
  expect(within(history).getAllByRole("row")).toHaveLength(9);
});

it("invests everything sold, cost of goods and profit, into the business's account", async () => {
  const own = { ...mmf, id: 5, name: "My CIC", holder: "OWN", movements: [] };
  const split = { held: "1700.00", cost: "900.00", profit: "800.00", gross_profit: "900.00", running_costs: "100.00" };
  api.mockImplementation(async (path, options) => {
    if (options?.method === "POST") return {};
    const listed = listing(mmf);
    return { ...listed, investments: [{ ...listed.investments[0], holder: "BUSINESS" }, own], business_in_places: "1700.00",
      business_places: [{ key: "CASH", method: "CASH", label: "Cash drawer", expected: "1700.00" }], not_invested_split: split };
  });
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const card = (await screen.findByText("Not invested yet")).closest("article");
  expect(card).toHaveTextContent("Cost of goods KSh 900");
  expect(card).toHaveTextContent("Profit KSh 800 (after KSh 100 running costs paid from it)");
  fireEvent.click(screen.getByRole("button", { name: "Invest what was sold" }));
  const form = screen.getByRole("form", { name: "Invest what was sold" });
  expect(within(form).getByText("Profit").closest("div")).toHaveTextContent("KSh 800");
  expect(within(form).queryByText(/My CIC/)).toBeNull();
  await act(async () => { fireEvent.submit(form); });
  const sent = JSON.parse(api.mock.calls.find(([path]) => path === "/api/v1/accounting/investments/sold/")[1].body);
  expect(sent).toMatchObject({ business_fund: 3 });
  expect(sent).not.toHaveProperty("profit");
  expect(sent).not.toHaveProperty("amount");
});

it("records the round amount really sent, and the rest stays in the drawer", async () => {
  const split = { held: "2928.00", cost: "290.00", profit: "2638.00", gross_profit: "2638.00", running_costs: "0.00" };
  api.mockImplementation(async (path, options) => (options?.method === "POST" ? {} : { ...listing({ ...mmf, holder: "BUSINESS" }), not_invested_split: split }));
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: "Invest what was sold" }));
  const form = screen.getByRole("form", { name: "Invest what was sold" });
  expect(within(form).getByLabelText(/Amount sent/)).toHaveValue(2928);
  fireEvent.change(within(form).getByLabelText(/Amount sent/), { target: { value: "2900" } });
  fireEvent.click(within(form).getByLabelText(/The other KSh 28 was not sent/));
  await act(async () => { fireEvent.click(within(form).getByRole("button", { name: "Invest it" })); });
  expect(JSON.parse(api.mock.calls.find(([path]) => path === "/api/v1/accounting/investments/sold/")[1].body)).toMatchObject({ amount: "2900" });
});

it("tells the owner M-Pesa commission kept in the float is not invested, and invests it from the float", async () => {
  const split = { held: "0.00", cost: "0.00", profit: "0.00", gross_profit: "0.00", running_costs: "0.00" };
  api.mockImplementation(async (path, options) => {
    if (options?.method === "POST") return {};
    const listed = listing(mmf);
    return { ...listed, investments: [{ ...listed.investments[0], holder: "BUSINESS" }], business_in_places: "0.00", business_places: [],
      not_invested_split: split, agency_commission: [{ outlet: 1, label: "Main M-Pesa", amount: "2638.00", shift: 39 }] };
  });
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const banner = await screen.findByRole("status", { name: "M-Pesa commission not invested" });
  expect(banner).toHaveTextContent("KSh 2,638 M-Pesa commission not invested yet");
  expect(banner).toHaveTextContent("It is in Main M-Pesa's float or drawer");
  fireEvent.click(within(banner).getByRole("button", { name: "Invest it" }));
  const form = screen.getByRole("form", { name: "Invest what was sold" });
  expect(within(form).getByText("M-Pesa commission").closest("div")).toHaveTextContent("KSh 2,638");
  expect(within(form).queryByText("Cost of goods")).toBeNull();
  fireEvent.change(within(form).getByLabelText("The commission leaves the agency"), { target: { value: "FLOAT" } });
  await act(async () => { fireEvent.submit(form); });
  const sent = JSON.parse(api.mock.calls.find(([path]) => path === "/api/v1/accounting/investments/sold/")[1].body);
  expect(sent).toMatchObject({ business_fund: 3, commission_from: "FLOAT" });
});

it("splits the business's money in its investments into cost of goods and profit", async () => {
  api.mockImplementation(async () => ({ ...listing(mmf), business_money_split: { total: "12230", cost: "7000", profit: "5150", interest: "150",
    in_investments: { cost: "7000", profit: "5150" } } }));
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const card = (await screen.findByText("The business's money in investments")).closest("article");
  expect(card).toHaveTextContent("Cost of goods KSh 7,000 · buys the stock again");
  expect(card).toHaveTextContent("Profit KSh 5,150 · with KSh 150 interest");
});

it("moves the business's money to its own account and can make the old one your own", async () => {
  const fresh = { ...mmf, id: 6, name: "CIC MMF BUSINESS ACCOUNT", holder: "BUSINESS", value: "0.00", shop_value: "0.00", owner_value: "0.00", movements: [] };
  api.mockImplementation(async (path, options) => {
    if (options?.method === "POST") return {};
    const listed = listing(mmf);
    return { ...listed, investments: [{ ...listed.investments[0], holder: "BUSINESS" }, fresh] };
  });
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const card = (await screen.findByRole("heading", { name: "Sanlam MMF" })).closest("li");
  fireEvent.click(within(card).getByRole("button", { name: "Switch to another account" }));
  const form = within(card).getByRole("form", { name: "Move to another account" });
  expect(within(form).getByLabelText(/Amount/)).toHaveValue(12150);
  expect(within(form).getByLabelText(/Then make this my own account/)).toBeChecked();
  await act(async () => { fireEvent.submit(form); });
  const sent = JSON.parse(api.mock.calls.find(([path]) => path === "/api/v1/accounting/investments/3/transfer/")[1].body);
  expect(sent).toMatchObject({ to: 6, amount: "12150", whose: "BUSINESS", make_own: true });
});

it("moves the business's money to your own account, and your own into the business's, saying what it becomes", async () => {
  const own = { ...mmf, id: 5, name: "My CIC", holder: "OWN", value: "500.00", shop_value: "0.00", owner_value: "500.00", movements: [] };
  api.mockImplementation(async (path, options) => {
    if (options?.method === "POST") return {};
    const listed = listing(mmf);
    return { ...listed, investments: [{ ...listed.investments[0], holder: "BUSINESS" }, own] };
  });
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const card = (await screen.findByRole("heading", { name: "Sanlam MMF" })).closest("li");
  fireEvent.click(within(card).getByRole("button", { name: "Switch to another account" }));
  const form = within(card).getByRole("form", { name: "Move to another account" });
  expect(within(form).getByText(/It becomes your own money, out of the business/)).toBeInTheDocument();
  fireEvent.change(within(form).getByLabelText(/Amount/), { target: { value: "2000" } });
  await act(async () => { fireEvent.submit(form); });
  const sent = JSON.parse(api.mock.calls.find(([path]) => path === "/api/v1/accounting/investments/3/transfer/")[1].body);
  expect(sent).toMatchObject({ to: 5, amount: "2000", whose: "BUSINESS" });
});

it("shows on the business's account how much of its money is cost of goods sold and how much is profit", async () => {
  api.mockImplementation(async () => ({ ...listing(mmf), investments: [{ ...listing(mmf).investments[0], holder: "BUSINESS", owner_value: "0.00" }],
    business_money_split: { total: "12150", cost: "7000", profit: "5150", interest: "150", in_investments: { cost: "7000", profit: "5150" } } }));
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const card = (await screen.findByRole("heading", { name: "Sanlam MMF" })).closest("li");
  expect(within(card).getByText("Of the business's money").closest("div")).toHaveTextContent("Cost of goods sold KSh 7,000");
  expect(within(card).getByText("Of the business's money").closest("div")).toHaveTextContent("Profit KSh 5,150 with KSh 150 interest");
});

it("shows only the business's money invested or to invest, never the M-Pesa agency's float and cash", async () => {
  api.mockImplementation(async () => ({ ...listing(mmf), business_money_to_invest: { total: "14450.00", in_investments: "12150.00", in_places: "2000.00", commission: "300.00" } }));
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const card = await screen.findByRole("article", { name: "The business's money, invested or to invest" });
  expect(card).toHaveTextContent("KSh 14,450");
  expect(card).toHaveTextContent("KSh 12,150 invested + KSh 2,000 in the drawer, till and bank, not invested yet + KSh 300 M-Pesa commission still in the agency");
  expect(card).toHaveTextContent("The M-Pesa agency's float and cash are not here");
  expect(screen.queryByRole("article", { name: "All the business's money" })).toBeNull();
});

it("shows what the business is worth in its own card, the M-Pesa agency on its own line", async () => {
  api.mockImplementation(async () => ({ ...listing(mmf), business_worth: { net_worth: "184168.03", owns: "184168.03", owes: "0", left_out: [], groups: [
    { key: "stock", side: "OWNS", amount: "136260.05", items: [] },
    { key: "agency", side: "OWNS", amount: "14872.00", items: [{ label: "Agency", amount: "14872.00", cash: "8675.00", float: "6197.00" }] },
    { key: "investments", side: "OWNS", amount: "32985.98", items: [] }] } }));
  render(<MemoryRouter><InvestmentsPage /></MemoryRouter>);
  const card = await screen.findByRole("region", { name: "What the business is worth" });
  expect(card).toHaveTextContent("KSh 184,168.03");
  expect(within(card).getByText("What the M-Pesa agency holds").closest("div")).toHaveTextContent("Float KSh 6,197 + cash KSh 8,675");
});

it("knows CIC's charge for money sent to the phone, and needs no explanation for it", async () => {
  const phone = { agrees: false, explain: true, warning: "", moves: [], accounts: [
    { investment: 4, name: own.name, holder: "OWN", shown: "371901.01", recorded: "371901.01", gap: "0", interest: "0", left: "0", recent: [] },
    { investment: 5, name: shop.name, holder: "BUSINESS", shown: "33695.00", recorded: "33708.00", gap: "-13.00", interest: "0", left: "-13.00", recent: [],
      phone: { charge: "13", sent: [{ id: 232, amount: "10000.00", occurred_on: "2026-12-17" }] } }] };
  api.mockImplementation(async (path, options) => (options?.method === "POST" ? phone : both));
  const form = await openCheck();
  fireEvent.click(within(form()).getByLabelText(/CIC's KSh 13\.00 charge for sending KSh 10,000\.00 \(.*17.*\) straight to the phone/));
  expect(within(form()).queryByLabelText("Explain the difference")).not.toBeInTheDocument();
  await act(async () => { fireEvent.click(within(form()).getByRole("button", { name: "Make the app match CIC" })); });
  expect(sentChecks()[1]).toEqual(expect.objectContaining({ answers: { 5: "PHONE" } }));
});
