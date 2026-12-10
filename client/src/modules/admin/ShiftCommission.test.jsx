import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { ShiftCommission } from "./ShiftCommission";

const money = (value) => `KSh ${Number(value).toLocaleString()}`;

it("lists each recent shift's commission, the open one first", () => {
  render(<ShiftCommission money={money} timeZone="Africa/Nairobi" shifts={[
    { id: 3, outlet: "Main", opened_at: "2026-12-10T03:00:00Z", closed_at: null, open: true, earned: "120", measured: 4, learned: 2, unknown: 1 },
    { id: 2, outlet: "Main", opened_at: "2026-12-09T03:00:00Z", closed_at: "2026-12-09T19:30:00Z", open: false, earned: "300", measured: 9, learned: 0, unknown: 0 },
  ]} />);
  expect(screen.getByRole("heading", { name: "M-Pesa commission per shift" })).toBeInTheDocument();
  expect(screen.getByText(/open now/).nextSibling).toHaveTextContent("≈ KSh 120 · 1 not worked out yet");
  expect(screen.getByText("KSh 300")).toBeInTheDocument();
  expect(screen.getByText(/KSh 420 over the last 2 shifts/)).toBeInTheDocument();
});

it("shows nothing without shifts", () => {
  const { container } = render(<ShiftCommission money={money} shifts={[]} />);
  expect(container).toBeEmptyDOMElement();
});
