import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
vi.mock("../../core/api/client", () => ({ api: vi.fn() }));
vi.mock("../../core/ui/alerts", () => ({ askForm: vi.fn() }));
vi.mock("../../core/auth/AuthContext", () => ({ useAuth: () => ({ user: { permissions: ["cyber.change_serviceworker", "accounting.add_expense"] } }) }));
import { api } from "../../core/api/client";
import { askForm } from "../../core/ui/alerts";
import { DoneBy, WorkersPage } from "./WorkersPage";

const period = (services, brought_in) => ({ services, brought_in, earned: String(Number(brought_in) * 0.4) });
const juma = { id: 1, name: "Juma", phone: "0711", pay_share: "40.00", active: true, all: period(12, "3600"), month: period(10, "3000"),
  week: period(4, "1200"), paid: "1000", to_pay: "440" };
const LIST = { workers: [juma, { ...juma, id: 2, name: "Wanjiru", pay_share: "0.00", active: false, to_pay: "0" }],
  totals: { all: period(12, "3600"), month: period(10, "3000"), week: period(4, "1200"), paid: "1000", to_pay: "440" } };
const DETAIL = { ...juma, recent: [{ id: 9, number: "J-9", when: "2026-11-30T10:00:00Z", total: "300", earned: "120", services: "Haircut", customer: "" }],
  payments: [] };

beforeEach(() => {
  vi.clearAllMocks();
  try { localStorage.clear(); } catch { /* no storage */ }
});

it("shows what each worker brought in and what is still to pay, and pays one as Staff pay", async () => {
  api.mockImplementation(async (path, options) => {
    if (path === "/api/v1/cyber/workers/") return LIST;
    if (path === "/api/v1/cyber/workers/1/pay/") return { ...DETAIL, paid: "1440", to_pay: "0" };
    if (path === "/api/v1/cyber/workers/1/") return DETAIL;
    throw new Error(`unexpected ${path} ${options?.method}`);
  });
  askForm.mockResolvedValue({ amount: "440", payment_method: "MPESA", paid_on: "2026-11-30", note: "" });
  render(<MemoryRouter><WorkersPage /></MemoryRouter>);
  const atWork = await screen.findByRole("region", { name: "At work" });
  const row = within(atWork).getByRole("button", { name: "Juma" }).closest("tr");
  expect(row).toHaveTextContent("40% share");
  expect(row).toHaveTextContent("1,200 · 4 services");
  expect(row).toHaveTextContent("440");
  expect(screen.getByRole("region", { name: "No longer work here" })).toHaveTextContent("Wanjiru");
  fireEvent.click(within(atWork).getByRole("button", { name: "Juma" }));
  const detail = await screen.findByRole("region", { name: "Juma" });
  expect(detail).toHaveTextContent("Haircut");
  fireEvent.click(within(detail).getByRole("button", { name: "Pay" }));
  expect(await screen.findByText(/paid to Juma, recorded under Money spent as Staff pay/)).toBeInTheDocument();
  const [, options] = api.mock.calls.find(([path]) => path === "/api/v1/cyber/workers/1/pay/");
  expect(JSON.parse(options.body)).toMatchObject({ amount: "440", payment_method: "MPESA", paid_on: "2026-11-30" });
});

it("asks who did it and remembers the last choice on this device", async () => {
  const workers = [{ id: 1, name: "Juma", active: true }, { id: 2, name: "Otieno", active: true }];
  const chosen = vi.fn();
  const { rerender } = render(<DoneBy workers={workers} value="" onChange={chosen} />);
  const select = screen.getByLabelText("Done by");
  expect(select).toBeRequired();
  fireEvent.change(select, { target: { value: "2" } });
  expect(chosen).toHaveBeenLastCalledWith("2");
  const next = vi.fn();
  rerender(<DoneBy workers={[...workers]} value="" onChange={next} />);
  await waitFor(() => expect(next).toHaveBeenCalledWith("2"));
  rerender(<DoneBy workers={[]} value="" onChange={next} />);
  expect(screen.queryByLabelText("Done by")).not.toBeInTheDocument();
});
