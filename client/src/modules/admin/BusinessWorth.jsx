// What the business is worth now, one line for each place its value is (owner 2026-12-02): the stock on the shelves
// at what it cost, what the M-Pesa agency holds (its float and cash: the agency's stock, on its own line), the
// business's money in investments and in the drawer, till and bank, and what it is owed; less what it owes.
const LINES = {
  stock: "Stock on the shelves (at what you paid)",
  agency: "What the M-Pesa agency holds",
  investments: "The business's money in investments",
  money: "Drawer, till and bank",
  commission: "Commission Safaricom still owes",
  receivables: "Customers owe you",
  payables: "You owe suppliers",
  expenses: "Running costs not yet paid",
};
const ORDER = ["stock", "agency", "investments", "money", "commission", "receivables", "payables", "expenses"];

function detail(group, money) {
  if (group.key === "agency") {
    const cash = group.items.reduce((sum, item) => sum + Number(item.cash || 0), 0);
    const float = group.items.reduce((sum, item) => sum + Number(item.float || 0), 0);
    return `Float ${money(float)} + cash ${money(cash)}`;
  }
  if (group.items.length > 1) return group.items.filter((item) => Number(item.amount)).map((item) => `${item.label} ${money(item.amount)}`).join(" · ");
  return "";
}

export function BusinessWorth({ worth, money }) {
  const groups = ORDER.map((key) => worth.groups.find((group) => group.key === key))
    .filter((group) => group && (Number(group.amount) !== 0 || group.key === "stock" || group.key === "agency"));
  return <section className="dashCard businessWorth" aria-labelledby="business-worth-title">
    <h2 id="business-worth-title">What the business is worth</h2>
    <p className="businessWorthTotal"><strong className={Number(worth.net_worth) < 0 ? "negative" : undefined}>{money(worth.net_worth)}</strong></p>
    <dl className="dashList">
      {groups.map((group) => {
        const owes = group.side === "OWES";
        const note = detail(group, money);
        return <div key={group.key}>
          <dt>{owes ? "Less: " : ""}{LINES[group.key] || group.label}{note && <small>{note}</small>}</dt>
          <dd className={owes || Number(group.amount) < 0 ? "negative" : undefined}>{owes ? "− " : ""}{money(group.amount)}</dd>
        </div>;
      })}
    </dl>
    {worth.left_out.length > 0 && <p className="muted">Not included because your account cannot see it: {worth.left_out.join(", ")}.</p>}
    <p className="muted">Stock counts at what it cost, not what it will sell for. Your own money is not in it.</p>
  </section>;
}
