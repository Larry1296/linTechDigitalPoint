import { expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { BusinessWorth } from "./BusinessWorth";

const money = (value) => `KSh ${Number(value).toLocaleString("en-KE", { maximumFractionDigits: 2 })}`;
const worth = {
  net_worth: "103007.98", owns: "103007.98", owes: "0", left_out: [],
  groups: [
    { key: "money", side: "OWNS", amount: "-50.00", items: [{ label: "Cash in the drawer", amount: "-50.00" }, { label: "Bank", amount: "0" }] },
    { key: "agency", side: "OWNS", amount: "14872.00", items: [{ label: "PENTRA NETWORKS", amount: "14872.00", cash: "8675.00", float: "6197.00" }] },
    { key: "investments", side: "OWNS", amount: "32985.98", items: [] },
    { key: "commission", side: "OWNS", amount: "0", items: [] },
    { key: "receivables", side: "OWNS", amount: "100", items: [] },
    { key: "stock", side: "OWNS", amount: "55100.00", items: [] },
    { key: "expenses", side: "OWES", amount: "0", items: [] },
  ],
};

it("adds up the stock, the M-Pesa agency on its own line and the business's money", () => {
  render(<BusinessWorth worth={worth} money={money} />);
  const card = screen.getByRole("region", { name: "What the business is worth" });
  expect(card).toHaveTextContent("KSh 103,007.98");
  const line = (text) => screen.getByText(text).closest("div");
  expect(line("Stock on the shelves (at what you paid)")).toHaveTextContent("KSh 55,100");
  expect(line("What the M-Pesa agency holds")).toHaveTextContent("Float KSh 6,197 + cash KSh 8,675");
  expect(line("What the M-Pesa agency holds")).toHaveTextContent("KSh 14,872");
  expect(line("The business's money in investments")).toHaveTextContent("KSh 32,985.98");
  expect(within(card).queryByText("Commission Safaricom still owes")).toBeNull();  // nothing owed: no line
});
