import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { DashboardPage } from "./DashboardPage";
import { api } from "../../core/api/client";
vi.mock("../../core/auth/AuthContext", () => ({ useAuth: () => ({ user: { organization: { id: 1 } } }) }));
vi.mock("../../core/api/client", () => ({ api: vi.fn() }));
const snapshot = () => ({
  organization: { id: 1, name: "Alpha Services", business_type: "SERVICES", currency: "KES", timezone: "Africa/Nairobi" },
  generated_at: "2026-09-21T09:00:00Z", business_date: "2026-09-21", financial_scope: "enabled_operations",
  today: { revenue: "120", cogs: null, expenses: null, profit: null, sales: 1, items_sold: 2 },
  business_units: [{ key: "CYBER", name: "Services", enabled: true, revenue: "120", profit: null, expenses: null, all_time: { revenue: "120", profit: null } }],
  cyber: { active_jobs: 2, ready_jobs: 1, jobs_today: 3 }, inventory: { restricted: true }, orders: { restricted: true }, mpesa: {},
  financial_trend: [{ month: "2026-09", sales: "120", profit: null, purchases: null, cogs: null, expenses: null }],
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.resetAllMocks(); });
it("shows the active business operations without drawing restricted profit", async () => {
  api.mockResolvedValue(snapshot());
  render(<DashboardPage />);
  expect(await screen.findByRole("heading", { name: "Alpha Services" })).toBeInTheDocument();
  expect(screen.queryByText("Current inventory")).not.toBeInTheDocument();
  expect(screen.queryByText("Everything in one place")).not.toBeInTheDocument();
  expect(document.querySelector(".trendProfit")).toBeNull();
});
it("refreshes figures, reports stale data and recovers", async () => {
  vi.useFakeTimers();
  api.mockResolvedValue(snapshot());
  render(<DashboardPage />);
  await act(async () => {});
  api.mockRejectedValueOnce(new Error("Offline"));
  await act(async () => { vi.advanceTimersByTime(15000); });
  expect(screen.getByRole("status")).toHaveTextContent("Can't update right now");
  api.mockResolvedValue({ ...snapshot(), owner_summary: { since: "2026-09-01", today: {}, all_time: { sales: "250", count: 2, items_sold: 3, profit: "250" }, this_month: { month: "2026-09-01", profit: "250" }, money: null } });
  await act(async () => { vi.advanceTimersByTime(15000); });
  expect(screen.getByRole("status")).not.toHaveTextContent("Can't update right now");
  expect(screen.getAllByText(/KES 250\.00/).length).toBeGreaterThan(0);
  cleanup();
  const calls = api.mock.calls.length;
  await act(async () => { vi.advanceTimersByTime(15000); });
  expect(api).toHaveBeenCalledTimes(calls);
});

it("shows purchase and expense totals and requests the selected report period", async () => {
  api.mockResolvedValue({ ...snapshot(),
    period_summary: { start: "2026-09-01", end: "2026-09-21", purchases: "200", opening_stock: "180", revenue: "200", cogs: "80", gross_profit: "120", expenses: "50", profit: "70" },
    expense_breakdown: [{ category: "Rent", business_unit: "CYBER", amount: "50" }],
  });
  render(<DashboardPage />);
  expect(await screen.findByRole("heading", { name: "Running costs" })).toBeInTheDocument();
  expect(screen.getByText("Stock bought from suppliers")).toBeInTheDocument();
  expect(screen.getByRole("rowheader", { name: "Rent" })).toBeInTheDocument();
  expect(screen.getByText("KES 70.00 profit")).toBeInTheDocument();
  // The profit is shown as a sum anyone can check: sales − cost of what was sold − running costs.
  expect(screen.getByText("Sales KES 200.00 − what the sold items cost you KES 80.00 − running costs KES 50.00 = KES 70.00 profit")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-09-10" } });
  fireEvent.click(screen.getByRole("button", { name: "Apply dates" }));
  await waitFor(() => expect(api).toHaveBeenLastCalledWith("/api/v1/inventory/dashboard/?start=2026-09-10&end=2026-09-21"));
});

it("shows profit with the M-Pesa commission Safaricom has not paid yet", async () => {
  api.mockResolvedValue({ ...snapshot(),
    period_summary: { start: "2026-10-01", end: "2026-10-09", purchases: "0", opening_stock: "0", revenue: "200", cogs: "80", gross_profit: "120", expenses: "150", profit: "-30" },
    mpesa_unpaid: { amount: "1250", months: ["October 2026"], profit_with: "1220" },
  });
  render(<DashboardPage />);
  const note = await screen.findByRole("note");
  expect(note).toHaveTextContent("M-Pesa commission not paid yet: about KES 1,250.00 earned in October 2026");
  expect(note).toHaveTextContent("Profit or loss with it: KES 1,220.00 profit");
});

it("brings together only each part's profit and sends each part's own figures and money to its page", async () => {
  api.mockResolvedValue({ ...snapshot(), owner_summary: { all_time: { profit: "1100" }, money: { expected: "999", places: [] },
    this_month: { month: "2026-12-01", profit: "300" }, last_month: { month: "2026-11-01", profit: "800", complete: true } },
    mpesa: { in_operation: "30000", cash: "10000", float: "20000" },
    business_units: [{ ...snapshot().business_units[0], all_time: { revenue: "500", cogs: "0", expenses: "100", profit: "400" } },
      { key: "MPESA", name: "M-Pesa agency", enabled: true, revenue: "0", all_time: { revenue: "700", cogs: "0", expenses: "0", profit: "700" } }] });
  render(<DashboardPage />);
  expect(await screen.findByRole("heading", { name: "Each part's own figures" })).toBeInTheDocument();
  // The profit card: this month leads once it has profit, with the total since the start and last month under it.
  const card = screen.getByRole("heading", { name: "Profit and how the business is doing" }).closest("section");
  expect(card).toHaveTextContent("This month, December 2026 so farKES 300.00 profit");
  expect(card).toHaveTextContent("KES 1,100.00 profit");
  expect(card).toHaveTextContent("Services KES 400.00 profit · M-Pesa agency KES 700.00 profit");
  expect(card).toHaveTextContent("Last month, November 2026KES 800.00 profit");
  expect(card).not.toHaveTextContent("still waiting");
  expect(screen.queryByText(/Money you should/)).toBeNull();
  expect(screen.queryByText("KES 30,000.00")).toBeNull();  // the agency's money is on its own page
  for (const link of screen.getAllByRole("link", { name: "M-Pesa agency" })) expect(link).toHaveAttribute("href", "/admin/mpesa");
  for (const link of screen.getAllByRole("link", { name: "Services" })) expect(link).toHaveAttribute("href", "/admin/cyber");
});

it("always shows investment interest in the profit when the business invests, KES 0 before any is recorded, and takes off what customers still owe", async () => {
  api.mockResolvedValue({ ...snapshot(), enabled_modules: ["investments", "pos"],
    period_summary: { start: "2026-10-01", end: "2026-10-09", purchases: "0", opening_stock: "0", revenue: "2000", cogs: "1200", gross_profit: "800",
      expenses: "100", interest: "0", owed_profit: "300", profit: "400" },
  });
  render(<DashboardPage />);
  const sum = (await screen.findAllByText(/^Sales KES 2,000.00/))[0];
  expect(sum).toHaveTextContent("+ interest on investments KES 0.00");
  expect(sum).toHaveTextContent("− profit still owed by customers KES 300.00 = KES 400.00 profit");
});

it("leads with last month until this month has profit, and says it is still waiting for its M-Pesa commission", async () => {
  api.mockResolvedValue({ ...snapshot(), owner_summary: { all_time: { profit: "1100" }, money: null,
    this_month: { month: "2026-12-01", profit: "0" }, last_month: { month: "2026-11-01", profit: "800", complete: false } } });
  render(<DashboardPage />);
  const card = (await screen.findByRole("heading", { name: "Profit and how the business is doing" })).closest("section");
  expect(card).toHaveTextContent("Last month, November 2026KES 800.00 profit");
  expect(card).toHaveTextContent("December 2026 has no profit yet, so last month's is shown until it does.");
  expect(card).toHaveTextContent("Still waiting for its M-Pesa commission, paid by the 5th");
});

it("shows today against the opening hours, the month's pace and every month with the running total", async () => {
  api.mockResolvedValue({ ...snapshot(), business_date: "2026-12-10", owner_summary: { since: "2026-10-01", all_time: { profit: "1600" }, money: null,
    today: { profit: "400" }, pace: { opens: 9, closes: 22, state: "open", hours_open: 4, hours_left: 9, hours_total: 13 },
    this_month: { month: "2026-12-01", profit: "1000" }, last_month: { month: "2026-11-01", profit: "500", complete: true },
    months: [{ month: "2026-10-01", profit: "100", total: "100" }, { month: "2026-11-01", profit: "500", total: "600" }, { month: "2026-12-01", profit: "1000", total: "1600" }] } });
  render(<DashboardPage />);
  const card = (await screen.findByRole("heading", { name: "Profit and how the business is doing" })).closest("section");
  expect(card).toHaveTextContent("Open since 9 am: 4 h so far, 9 h left until 10 pm.");
  expect(card).toHaveTextContent("About KES 100.00 an hour. At this pace, about KES 1,300.00 profit by closing.");
  expect(card).toHaveTextContent("A day this month, on averageKES 100.00");
  expect(card).toHaveTextContent("At this pace, December 2026 ends at aboutKES 3,100.00 profit");
  const rows = [...card.querySelectorAll("tbody tr")].map((row) => row.textContent);
  expect(rows).toEqual(["Oct 2026KES 100.00 profitKES 100.00 profit", "Nov 2026KES 500.00 profitKES 600.00 profit", "Dec 2026 (so far)KES 1,000.00 profitKES 1,600.00 profit"]);
});

it("opens a month record by record: each item sold with its price, cost and profit, and each payment and cost", async () => {
  const month = { month: "2026-11-01", profit: "1290", sold: "1620", adds_up: true, sections: [
    { key: "goods", title: "Goods sold", note: "Each item.", total: "420", sold_for: "900", cost: "480", items: [{ name: "Charger", quantity: "3", sold_for: "900", cost: "480", profit: "420",
      sales: [{ date: "2026-11-03", sale: "S-1", quantity: "2", price: "300", sold_for: "600", cost: "320", profit: "280" }] }] },
    { key: "commission", title: "M-Pesa commission", note: "Paid.", total: "700", lines: [{ date: "2026-11-30", about: "Safaricom commission for November 2026", part: "M-Pesa", amount: "700" }] },
    { key: "interest", title: "Interest on investments", note: "Earned.", total: "250", lines: [{ date: "2026-11-15", about: "Interest earned on CIC MMF", part: null, amount: "250" }] },
    { key: "expenses", title: "Running costs", note: "Costs.", total: "-100", lines: [{ date: "2026-11-02", about: "Rent: Stall rent", part: "Shop", amount: "-100" }] }] };
  api.mockImplementation((path) => Promise.resolve(path.includes("/dashboard/month/") ? month : { ...snapshot(), business_date: "2026-12-10",
    owner_summary: { since: "2026-10-01", all_time: { profit: "1290" }, money: null, today: { profit: "0" },
      this_month: { month: "2026-12-01", profit: "0" }, last_month: { month: "2026-11-01", profit: "1290", complete: true },
      months: [{ month: "2026-11-01", profit: "1290", total: "1290" }, { month: "2026-12-01", profit: "0", total: "1290" }] } }));
  render(<DashboardPage />);
  fireEvent.click(await screen.findByRole("button", { name: "Nov 2026" }));
  const panel = (await screen.findByRole("heading", { name: "What made November 2026's profit" })).closest("section");
  await waitFor(() => expect(panel).toHaveTextContent("Profit for November 2026 = KES 1,290.00 profit"));
  expect(api).toHaveBeenCalledWith("/api/v1/inventory/dashboard/month/?month=2026-11");
  expect(panel).toHaveTextContent("Charger3KES 900.00KES 480.00+ KES 420.00");
  expect(panel).toHaveTextContent("Safaricom commission for November 2026+ KES 700.00");
  expect(panel).toHaveTextContent("Interest earned on CIC MMF+ KES 250.00");
  expect(panel).toHaveTextContent("Rent: Stall rent (Shop)− KES 100.00");
  fireEvent.click(screen.getByRole("button", { name: "Charger" }));
  expect(panel).toHaveTextContent("Nov 3 · S-12 × KES 300.00KES 600.00KES 320.00+ KES 280.00");
});

it("puts today's selling first and a running cost paid today on its own line, never as a loss pace", async () => {
  api.mockResolvedValue({ ...snapshot(), business_date: "2026-12-04", owner_summary: { since: "2026-10-01", all_time: { profit: "1600" }, money: null,
    today: { profit: "-151.40", expenses: "200" }, pace: { opens: 9, closes: 22, state: "open", hours_open: 4, hours_left: 9, hours_total: 13 },
    this_month: { month: "2026-12-01", profit: "1000" }, last_month: { month: "2026-11-01", profit: "500", complete: true }, months: [] } });
  render(<DashboardPage />);
  const card = (await screen.findByRole("heading", { name: "Profit and how the business is doing" })).closest("section");
  expect(card).toHaveTextContent("KES 48.60 profit from selling so far");
  expect(card).toHaveTextContent("Running costs paid today: KES 200.00, already taken out of the business's money. After them, today stands at KES 151.40 loss");
  expect(card).toHaveTextContent("About KES 12.15 an hour. At this pace, about KES 157.95 profit by closing.");
});
