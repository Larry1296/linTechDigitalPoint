import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { CountDrawerForm, NotesForm, NotesStrip } from "./DrawerNotes";

const drawer = { count: { 1000: 17, 500: 1, 200: 18, 100: 17, 50: 17, coins: "325.00" }, total: "23975.00", expected: "23975.00", difference: "0",
  pending: [], differences: [] };
const deposit = { ids: [9], type: "CUSTOMER_DEPOSIT", amount: "500.00", cash: "500.00", occurred_at: "2026-12-17T07:00:00Z" };

it("shows every note and the coins, and whether they match the records", () => {
  const { rerender } = render(<NotesStrip drawer={drawer} onCount={() => {}} onEnter={() => {}} />);
  const strip = screen.getByRole("region", { name: "Notes and coins in the drawer" });
  expect(strip).toHaveTextContent("1,00017500120018100175017Coins325");
  expect(strip).toHaveTextContent("KSh 23,975 ✓ matches the records");
  rerender(<NotesStrip drawer={{ ...drawer, difference: "-50", pending: [deposit],
    differences: [{ id: 1, type: "CUSTOMER_DEPOSIT", expected: "500", entered: "450", at: "2026-12-17T07:00:00Z" }] }} onCount={() => {}} onEnter={() => {}} />);
  expect(strip).toHaveTextContent("KSh 50 less than the records");
  expect(strip).toHaveTextContent("1 transaction to enter");
  expect(strip).toHaveTextContent("deposit: KSh 450 entered, KSh 500 recorded");
});

it("a deposit's notes save only when they add up to it, with change given back", async () => {
  const onSave = vi.fn(async () => {});
  render(<NotesForm items={[deposit]} onSave={onSave} onLater={() => {}} />);
  expect(screen.getByRole("button", { name: "Save notes" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "One 1000 note more in" }));
  expect(screen.getByRole("status")).toHaveTextContent("KSh 500 more than the deposit");
  fireEvent.click(screen.getByLabelText("I gave change back"));
  fireEvent.change(screen.getByLabelText("200 notes given back"), { target: { value: "2" } });
  fireEvent.change(screen.getByLabelText("Coins given back"), { target: { value: "100" } });
  expect(screen.getByRole("status")).toHaveTextContent("✓ Adds up to the deposit: KSh 500");
  fireEvent.click(screen.getByRole("button", { name: "Save notes" }));
  await waitFor(() => expect(onSave).toHaveBeenCalledWith({ transactions: [9], accept_difference: false,
    changes: { 1000: 1, 500: 0, 200: -2, 100: 0, 50: 0, coins: "-100" } }));
});

it("a short deposit is saved only by saying so, and a withdrawal sends notes out", async () => {
  const onSave = vi.fn(async () => {});
  const { unmount } = render(<NotesForm items={[deposit]} onSave={onSave} onLater={() => {}} />);
  fireEvent.change(screen.getByLabelText("200 notes in"), { target: { value: "2" } });
  fireEvent.submit(screen.getByRole("form"));
  expect(onSave).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Save anyway, KSh 100 short" }));
  await waitFor(() => expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ accept_difference: true })));
  unmount();
  render(<NotesForm items={[{ ...deposit, type: "CUSTOMER_WITHDRAWAL", cash: "-500.00" }]} onSave={onSave} onLater={() => {}} />);
  expect(screen.getByRole("heading", { name: "Which notes went out?" })).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("500 notes out"), { target: { value: "1" } });
  fireEvent.click(screen.getByRole("button", { name: "Save notes" }));
  await waitFor(() => expect(onSave).toHaveBeenLastCalledWith(expect.objectContaining({ changes: expect.objectContaining({ 500: -1, 1000: -0 }) })));
});

it("the full count starts from the running one and says what differs", async () => {
  const onSave = vi.fn(async () => {});
  render(<CountDrawerForm drawer={drawer} onSave={onSave} onCancel={() => {}} />);
  expect(document.querySelector(".noteSum")).toHaveTextContent("✓ Matches the records: KSh 23,975");
  fireEvent.change(screen.getByLabelText("Number of 100 notes"), { target: { value: "16" } });
  expect(document.querySelector(".noteSum")).toHaveTextContent("KSh 100 less than the records");
  fireEvent.click(screen.getByRole("button", { name: "Save this count" }));
  await waitFor(() => expect(onSave).toHaveBeenCalledWith({ cash_count: { 1000: 17, 500: 1, 200: 18, 100: 16, 50: 17, coins: "325" } }));
});

const row = (id, cash, type = "CUSTOMER_DEPOSIT") => ({ ids: [id], type, cash: String(cash), occurred_at: "2026-12-18T08:11:00Z" });
const tap = (name, times = 1) => { for (let n = 0; n < times; n += 1) fireEvent.click(screen.getByRole("button", { name })); };

it("ten deposits take one set of notes", async () => {
  const onSave = vi.fn(async () => {});
  const items = [113, 114, 115, 116, 117, 118, 119, 120, 158, 160].map((amount, n) => row(n + 1, amount));
  render(<NotesForm items={items} onSave={onSave} />);
  expect(screen.getByText(/1,250 in/)).toBeInTheDocument();
  tap("One 500 note more in");
  tap("One 200 note more in", 2);
  tap("One 100 note more in", 2);
  expect(screen.getByRole("button", { name: "Save notes" })).toBeDisabled();
  tap("One 50 note more in", 3);
  expect(screen.getByText(/Adds up to the 10 transactions/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Save notes" }));
  await waitFor(() => expect(onSave).toHaveBeenCalledWith({ transactions: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10], accept_difference: false,
    changes: { 1000: 0, 500: 1, 200: 2, 100: 2, 50: 3, coins: "0" } }));
});

it("deposits and withdrawals together, with one left for later", async () => {
  const onSave = vi.fn(async () => {});
  render(<NotesForm items={[row(1, 500), row(2, -1000, "CUSTOMER_WITHDRAWAL"), row(3, 50)]} onSave={onSave} />);
  fireEvent.click(screen.getAllByRole("checkbox", { hidden: true })[2]);
  tap("One 500 note more in");
  tap("One 1000 note more out");
  fireEvent.click(screen.getByRole("button", { name: "Save notes" }));
  await waitFor(() => expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ transactions: [1, 2], changes: expect.objectContaining({ 1000: -1, 500: 1 }) })));
});
