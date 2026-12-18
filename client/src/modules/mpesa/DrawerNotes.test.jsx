import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { NotesForm } from "./DrawerNotes";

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
