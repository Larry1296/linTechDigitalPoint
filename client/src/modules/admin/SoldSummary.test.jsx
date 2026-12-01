import { render, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";
import { SoldSummary } from "./SoldSummary";

const money = (value) => `KES ${Number(value).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const sold = {
  total: "1570.00",
  groups: [
    { key: "GOODS", name: "Goods", amount: "600.00", lines: [{ code: "4000", name: "Products", amount: "600.00", sales: 1, quantity: "2.000" }] },
    { key: "SERVICES", name: "Services", amount: "20.00", lines: [{ code: "4020", name: "Services", amount: "20.00", sales: 1, quantity: "2.000" }] },
    { key: "COMMISSION", name: "Commission", amount: "700.00", lines: [{ code: "4010", name: "M-Pesa agency", amount: "700.00", months_paid: 1, coming: "180.00", coming_months: ["November 2026"] }] },
    { key: "INTEREST", name: "Interest", amount: "250.00", lines: [{ code: "4910", name: "Interest earned", amount: "250.00" }] },
  ],
};

test("shows each kind of income with its share, what is behind it, and the total they add up to", () => {
  render(<SoldSummary sold={sold} since="2026-09-01" owedSales="300" money={money} />);
  const card = screen.getByRole("region", { name: "Everything sold and earned" });
  expect(within(card).getByText(/^Since you started · .*2026$/)).toBeInTheDocument();
  expect(within(card).getAllByText("KES 1,570.00").length).toBeGreaterThan(0);
  const goods = within(card).getByRole("article", { name: "Goods" });
  expect(within(goods).getByText("38%")).toBeInTheDocument();
  expect(within(goods).getByText("1 sale · 2 items sold")).toBeInTheDocument();
  expect(within(goods).getByText("Products sold")).toBeInTheDocument();
  expect(within(goods).getByRole("link", { name: /See sales/ })).toHaveAttribute("href", "/admin/sales-history");
  const commission = within(card).getByRole("article", { name: "Commission" });
  expect(within(commission).getByText("Paid to you by Safaricom")).toBeInTheDocument();
  expect(within(commission).getByText(/Safaricom has paid 1 month · KES 180.00 more worked out for November 2026, counted once it is paid/)).toBeInTheDocument();
  expect(within(card).getByRole("img", { name: "Share of the total: Goods 38%, Services 1%, Commission 45%, Interest 16%" })).toBeInTheDocument();
  expect(within(card).getByText("Total sold and earned")).toBeInTheDocument();
  expect(within(card).getByText(/It is not the money you have now/)).toBeInTheDocument();
  expect(within(card).getByText("Goods + Services + Commission + Interest = total sold and earned")).toBeInTheDocument();
  expect(within(card).getByText(/KES 600.00 \+ KES 20.00 \+ KES 700.00 \+ KES 250.00 =/)).toBeInTheDocument();
  expect(within(card).getByText(/Includes KES 300.00 sold on credit/)).toBeInTheDocument();
});

test("shows nothing when the viewer may see no part of the business", () => {
  const { container } = render(<SoldSummary sold={null} money={money} />);
  expect(container).toBeEmptyDOMElement();
});

test("shows in a simple sum how what was earned became the business's money now", () => {
  // LinTech's own figures on 14 Nov 2026: 23,009.08 earned; 25,234.08 in CIC and 500 sold today, not invested yet.
  const bridge = { money_now: "25734.08", in_places: "500.00", in_investments: "25234.08", interest: "911.08", funds: ["CIC"], lines: [
    { key: "not_received", amount: "-480.00" }, { key: "starting", amount: "800.00" }, { key: "own_for_suppliers", amount: "6909.60" },
    { key: "found", amount: "605.00" }, { key: "agency", amount: "1800.00" }, { key: "suppliers", amount: "-6909.60" }] };
  render(<SoldSummary sold={{ ...sold, total: "23009.08" }} bridge={bridge} money={money} />);
  const sum = screen.getByRole("region", { name: "From what was earned to the money you have" });
  const steps = [...sum.querySelectorAll(".soldSteps > div")].map((row) => row.textContent);
  expect(steps).toEqual(["Earned from sales and workThe total aboveKES 23,009.08",
    "+ Money that came from elsewhereKES 800.00 the money it started with · KES 605.00 already in the investment before the app saw it · KES 1,800.00 moved in from the M-Pesa agency+ KES 3,205.00",
    "− Still owed by customersSold, not paid yet− KES 480.00",
    "= The business's money nowKES 25,234.08 in CIC, with the KES 911.08 interest it earned there · KES 500.00 in the drawer, till and bank: sold, not invested yetKES 25,734.08"]);
  // Stock paid from the owner's own pocket is a note, not added and taken away.
  expect(within(sum).getByText(/You paid suppliers KES 6,909.60 from your own pocket/)).toBeInTheDocument();
  expect(within(sum).getByRole("link", { name: "KES 500.00 in the drawer, till and bank: sold, not invested yet" })).toHaveAttribute("href", "/admin/money-check");
  expect(within(sum).getByRole("link", { name: "KES 25,234.08 in CIC" })).toHaveAttribute("href", "/admin/investments");
  expect(screen.getByRole("link", { name: /The business's money now/ })).toHaveTextContent("KES 25,234.08 in CIC + KES 500.00 in the drawer, till and bank = KES 25,734.08");
});

test("says all of the business's money is in investments when the drawer, till and bank hold none", () => {
  const bridge = { money_now: "25234.08", in_places: "0.00", in_investments: "25234.08", interest: "0", funds: ["CIC"], lines: [
    { key: "starting", amount: "800.00" }, { key: "suppliers", amount: "-1000.00" }, { key: "expenses", amount: "-200.00" }] };
  render(<SoldSummary sold={{ ...sold, total: "25634.08" }} bridge={bridge} money={money} />);
  const sum = screen.getByRole("region", { name: "From what was earned to the money you have" });
  const paid = within(sum).getByText("− Paid out").closest("div");
  expect(paid).toHaveTextContent("− Paid outKES 1,000.00 paid to suppliers · KES 200.00 running costs− KES 1,200.00");
  expect(within(sum).getByText(/nothing in the drawer, till or bank/)).toBeInTheDocument();
  // The dashboard shows the money the business holds at a glance, next to the total sold and earned.
  const now = screen.getByRole("link", { name: /The business's money now/ });
  expect(now).toHaveTextContent("The business's money nowKES 25,234.08All of it kept in investments");
  expect(now).toHaveAttribute("href", "/admin/investments");
});

test("shows the money not invested yet beside the business's money, and says why when it is below zero", () => {
  // LinTech on 23 Nov 2026: everything went into CIC, then 100 was lent from the cash drawer.
  const bridge = { money_now: "31384.00", in_places: "-100.00", in_investments: "31484.00", interest: "0", funds: ["CIC MMF"],
    lines: [{ key: "loans", amount: "-100.00" }],
    places: [{ label: "Cash drawer", amount: "-100.00" }, { label: "Lipa na M-Pesa till", amount: "0.00" }, { label: "Bank", amount: "0.00" }] };
  render(<SoldSummary sold={{ ...sold, total: "31484.00" }} bridge={bridge} money={money} />);
  const tile = screen.getByRole("link", { name: "Not invested yet: − KES 100.00" });
  expect(tile).toHaveAttribute("href", "/admin/money-check");
  expect(tile).toHaveClass("below");
  expect(tile).toHaveTextContent("Cash drawer − KES 100.00");
  expect(tile).not.toHaveTextContent("Bank");  // places holding nothing are not listed
  expect(tile).toHaveTextContent(/more was paid out of the cash drawer than the app saw come in, such as money lent/);
});

test("shows nothing is left to invest when every place is empty", () => {
  const bridge = { money_now: "31484.00", in_places: "0.00", in_investments: "31484.00", interest: "0", funds: ["CIC MMF"], lines: [],
    places: [{ label: "Cash drawer", amount: "0.00" }] };
  render(<SoldSummary sold={{ ...sold, total: "31484.00" }} bridge={bridge} money={money} />);
  const tile = screen.getByRole("link", { name: "Not invested yet: KES 0.00" });
  expect(tile).not.toHaveClass("below");
  expect(tile).toHaveTextContent("Everything is invested");
});

test("shows the business's money now split into cost of goods and profit, with the interest in it", () => {
  const bridge = { money_now: "34814.08", in_places: "80.00", in_investments: "34734.08", interest: "911.08", funds: ["CIC MMF"], lines: [],
    money_split: { total: "34814.08", cost: "19930.02", profit: "14884.06", interest: "911.08" } };
  render(<SoldSummary sold={{ ...sold, total: "30000.00" }} bridge={bridge} money={money} />);
  const card = screen.getByRole("link", { name: /The business's money now/ });
  expect(card).toHaveTextContent("Cost of goods KES 19,930.02 · buys the stock again");
  expect(card).toHaveTextContent("Profit KES 14,884.06 · with KES 911.08 interest");
});

test("counts the M-Pesa agency's float and cash in the business's money now", () => {
  const bridge = { lines: [{ key: "agency_money", amount: "25000" }], money_now: "27300", in_places: "2000", in_investments: "0",
    in_agency: "25300", agency: { cash: "5000", float: "20300", total: "25300", commission: "300", live: true }, funds: [], places: [] };
  render(<SoldSummary sold={{ groups: [{ key: "COMMISSION", name: "Commission", amount: "2300", lines: [{ code: "4010", amount: "2300" }] }], total: "2300" }}
    bridge={{ ...bridge, money_split: { total: "2000", cost: "1500", profit: "500", interest: "0" } }} money={(value) => `KES ${Number(value).toLocaleString()}`} />);
  // The agency's float and cash are stock, like goods; its commission still in the float is profit.
  const what = screen.getByLabelText("What the money is");
  expect(what).toHaveTextContent("Stock KES 26,500 · keeps the business running");
  expect(what).toHaveTextContent("KES 1,500 cost of goods (buys them again) + KES 25,000 M-Pesa float and cash");
  expect(what).toHaveTextContent("+ Profit KES 800 · with KES 300 M-Pesa commission still in the agency, not invested yet");
  expect(what).toHaveTextContent("= KES 27,300");
  expect(screen.getByRole("link", { name: /The business's money now/ })).toHaveTextContent("KES 2,000 in the drawer, till and bank + KES 25,300 in the M-Pesa agency = KES 27,300");
  expect(screen.getByText(/put in to run the M-Pesa agency/)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /KES 25,300 in the M-Pesa agency: KES 20,300 float and KES 5,000 cash in today's shift, with KES 300 commission not invested yet/ }))
    .toHaveAttribute("href", "/admin/mpesa");
});
