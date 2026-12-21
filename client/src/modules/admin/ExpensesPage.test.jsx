import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import { ExpensesPage } from "./LedgerPage";
import { api } from "../../core/api/client";

vi.mock("../../core/api/client", () => ({ api: vi.fn() }));
vi.mock("../../core/data/liveRefresh", () => ({ useLiveRefresh: () => {} }));
const parts = [{ key: "SHOP", name: "Shop" }, { key: "CYBER", name: "Cyber café" }, { key: "MPESA", name: "M-Pesa" }];
const auth = vi.hoisted(() => ({ organization: null, permissions: [] }));
vi.mock("../../core/auth/AuthContext", () => ({ useAuth: () => ({ user: { organization: auth.organization, permissions: auth.permissions } }) }));
const LINTECH = { enabled_modules: ["inventory", "pos", "services", "mpesa"], structure: "PARTS", money_mode: "ONE_DRAWER", parts };
let posted;
beforeEach(() => {
  vi.clearAllMocks();
  auth.organization = LINTECH;
  auth.permissions = [];
  posted = null;
  api.mockImplementation(async (path, options) => {
    if (path === "/api/v1/accounting/categories/") return [{ id: 4, name: "Rent" }];
    if (path === "/api/v1/accounting/expenses/" && options?.method === "POST") { posted = JSON.parse(options.body); return {}; }
    if (path === "/api/v1/accounting/expenses/") return [{ id: 1, description: "October rent", category: "Rent", business_unit: "SHOP", amount: "6000",
      shares: { SHOP: "3000", CYBER: "2000", MPESA: "1000" }, paid: "6000", outstanding: "0", status: "PAID", incurred_on: "2026-10-01" }];
    return {};
  });
});
const fill = () => {
  fireEvent.change(screen.getByLabelText("What was it for?"), { target: { value: "October rent" } });
  fireEvent.change(screen.getByLabelText("Category"), { target: { value: "Rent" } });
  fireEvent.change(screen.getByLabelText("Amount"), { target: { value: "6000" } });
};
const record = () => act(async () => { fireEvent.click(screen.getByRole("button", { name: "Record expense" })); });

it("shares a cost such as rent between the parts, by the amounts the owner enters", async () => {
  render(<MemoryRouter><ExpensesPage /></MemoryRouter>);
  expect(await screen.findByText(/shared: Shop 3,000 · Cyber café 2,000 · M-Pesa 1,000/)).toBeInTheDocument();
  fill();
  fireEvent.click(screen.getByLabelText(/Shared by Shop, Cyber café and M-Pesa/));
  expect(screen.getByLabelText(/By what each part earned in the last 30 days/)).toBeChecked();
  fireEvent.click(screen.getByLabelText("I will enter each part's share"));
  fireEvent.change(screen.getByLabelText("Shop's share"), { target: { value: "3000" } });
  fireEvent.change(screen.getByLabelText("Cyber café's share"), { target: { value: "2000" } });
  expect(screen.getByRole("status")).toHaveTextContent("1000.00 still to share.");
  fireEvent.change(screen.getByLabelText("M-Pesa's share"), { target: { value: "1000" } });
  expect(screen.getByRole("status")).toHaveTextContent("The shares make the whole amount.");
  await record();
  expect(posted).toMatchObject({ amount: "6000", split: "AMOUNTS", shares: { SHOP: "3000", CYBER: "2000", MPESA: "1000" } });
});

it("records a cost for one part, or shares it by what each part earned", async () => {
  render(<MemoryRouter><ExpensesPage /></MemoryRouter>);
  await screen.findByText("October rent");
  fill();
  fireEvent.click(screen.getByLabelText("Cyber café"));
  await record();
  expect(posted).toMatchObject({ business_unit: "CYBER" });
  expect(posted.split).toBeUndefined();
  fill();
  fireEvent.click(screen.getByLabelText(/Shared by/));
  await record();
  expect(posted).toMatchObject({ split: "INCOME", shares: {} });
});

it("asks which drawer paid a shared cost when each part keeps its own cash", async () => {
  auth.organization = { ...LINTECH, money_mode: "SEPARATE_CASH" };
  render(<MemoryRouter><ExpensesPage /></MemoryRouter>);
  await screen.findByText("October rent");
  fill();
  fireEvent.click(screen.getByLabelText(/Shared by/));
  fireEvent.click(screen.getByLabelText("Equally between the parts"));
  fireEvent.change(screen.getByLabelText("Drawer"), { target: { value: "MPESA" } });
  await record();
  expect(posted).toMatchObject({ split: "EVEN", business_unit: "MPESA" });
});

it("asks nothing about parts in a business run as one", async () => {
  auth.organization = { ...LINTECH, structure: "SINGLE" };
  render(<MemoryRouter><ExpensesPage /></MemoryRouter>);
  await screen.findByText("October rent");
  expect(screen.queryByText("Which part of the business is it for?")).not.toBeInTheDocument();
  expect(screen.queryByText(/shared:/)).not.toBeInTheDocument();
});

const withMoney = (places) => (path, options) => {
  if (path === "/api/v1/accounting/categories/") return [{ id: 4, name: "Rent" }];
  if (path === "/api/v1/accounting/investments/") return { business_places: places, investments: [
    { id: 2, name: "CIC MMF", holder: "OWN", value: "275888.98", owner_value: "275888.98", shop_value: "0" },
    { id: 4, name: "CIC MMF BUSINESS ACCOUNT", holder: "BUSINESS", value: "32699.02", owner_value: "0", shop_value: "32699.02" }] };
  if (path === "/api/v1/accounting/expenses/" && options?.method === "POST") { posted = JSON.parse(options.body); return {}; }
  if (path === "/api/v1/accounting/expenses/") return [{ id: 1, description: "Shop rent", category: "Rent", business_unit: "SHOP", amount: "6000",
    shares: {}, paid: "6000", outstanding: "0", status: "PAID", incurred_on: "2026-12-01", paid_from: "the M-Pesa float", paid_at: "2026-12-01T09:30:00+03:00" }];
  return {};
};

it("pays a cost from the drawer or the M-Pesa float, never straight from an investment, now unless the time is changed", async () => {
  api.mockImplementation(async (...args) => withMoney([{ key: "CASH", method: "CASH", unit: null, label: "Cash drawer", expected: "20000" }])(...args));
  render(<MemoryRouter><ExpensesPage /></MemoryRouter>);
  expect(await screen.findByText(/paid from the M-Pesa float/)).toBeInTheDocument();
  expect(screen.getByRole("option", { name: "M-Pesa float" })).toBeInTheDocument();
  expect(screen.queryByRole("option", { name: /CIC MMF/ })).not.toBeInTheDocument();
  fill();
  fireEvent.change(screen.getByLabelText("Paid from"), { target: { value: "AGENCY_FLOAT" } });
  await record();
  expect(posted).toMatchObject({ payment_method: "AGENCY_FLOAT" });
  expect(posted.paid_at).toBeUndefined();  // the server stamps the moment it is recorded
  fill();
  fireEvent.change(screen.getByLabelText("Paid from"), { target: { value: "CASH" } });
  fireEvent.change(screen.getByLabelText("Paid at"), { target: { value: "2026-12-01T08:15" } });
  await record();
  expect(posted).toMatchObject({ payment_method: "CASH", paid_at: "2026-12-01T08:15" });
});

it("a cost above the money in hand says to take the rest out of an investment first, or records it anyway", async () => {
  auth.permissions = ["accounting.add_investmentmovement"];
  api.mockImplementation(async (...args) => withMoney([{ key: "CASH", method: "CASH", unit: null, label: "Cash drawer", expected: "2500" }])(...args));
  render(<MemoryRouter><ExpensesPage /></MemoryRouter>);
  await screen.findByText("Shop rent");
  fill();
  fireEvent.change(screen.getByLabelText("Paid from"), { target: { value: "CASH" } });
  await record();
  expect(posted).toBeNull();
  expect(screen.getByRole("alert")).toHaveTextContent("Not enough money in the cash drawer. It holds KSh 2,500.00 as far as the app knows, so KSh 3,500.00 more is needed.");
  expect(screen.getByRole("link", { name: /Take KSh 3,500.00 out of an investment/ }))
    .toHaveAttribute("href", "/admin/investments?take=3500.00&to=CASH&unit=SHOP&back=expenses");
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "The cash drawer has it: record anyway" })); });
  expect(posted).toMatchObject({ payment_method: "CASH", amount: "6000" });
});

const TAKEN = [{ id: 236, account: "CIC MMF BUSINESS ACCOUNT", on: "2026-12-19", for: "", amount: "2010.00", left: "2010.00", method: "MPESA", unit: "SHOP", place: "the Lipa na M-Pesa till" },
  { id: 237, account: "CIC MMF BUSINESS ACCOUNT", on: "2026-12-21", for: "tokens", amount: "1000.00", left: "1000.00", method: "MPESA", unit: "SHOP", place: "the Lipa na M-Pesa till" }];

it("pays from money taken out of an investment by itself, the withdrawal that fits, unless another place is picked", async () => {
  auth.permissions = ["accounting.view_investment"];
  const usual = withMoney([{ key: "CASH", method: "CASH", unit: null, label: "Cash drawer", expected: "810" }, { key: "MPESA", method: "MPESA", unit: null, label: "Till", expected: "3010" }]);
  api.mockImplementation(async (path, options) => (path === "/api/v1/accounting/expenses/to-spend/" ? TAKEN : usual(path, options)));
  render(<MemoryRouter><ExpensesPage /></MemoryRouter>);
  expect(await screen.findByRole("option", { name: "KSh 1,000 taken out on 21 Dec for tokens, in the Lipa na M-Pesa till" })).toBeInTheDocument();
  fill();
  fireEvent.change(screen.getByLabelText("Amount"), { target: { value: "950" } });
  expect(screen.getByLabelText("Paid from")).toHaveValue("OUT:237");
  expect(screen.getByText("KSh 50 of it stays to be spent.")).toBeInTheDocument();
  await record();
  expect(posted).toMatchObject({ spends: 237, amount: "950" });
  expect(posted.payment_method).toBeUndefined();
  fill();
  fireEvent.change(screen.getByLabelText("Amount"), { target: { value: "2010" } });
  expect(screen.getByLabelText("Paid from")).toHaveValue("OUT:236");
  fireEvent.change(screen.getByLabelText("Paid from"), { target: { value: "CASH" } });
  fireEvent.change(screen.getByLabelText("Amount"), { target: { value: "100" } });
  await record();
  expect(posted).toMatchObject({ payment_method: "CASH", amount: "100" });
  expect(posted.spends).toBeUndefined();
});
