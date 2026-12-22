# Chama management

A Pro tool for business owners who are also the treasurer (or another leader) of a chama: a savings group whose
members contribute an agreed amount every day, week or month, and usually take turns receiving the money
(merry-go-round). It can be chosen as a tool at registration, which adds a **Your chama** step, or set up later from
the dashboard (**Set up a chama**) or the **Chama** menu. Both use the same form (`client/src/modules/chama/ChamaSetupFields.jsx`).
Setting it up from the dashboard turns the `chama` module on for the business, within its plan.

## Kept apart from the shop

The chama's money belongs to its members. Nothing in `apps/chama` posts to the shop's cash book (`CashEntry`) or
ledger (`JournalEntry`), so the shop's sales, profit, money check, net worth and reports never include it. The chama
keeps its own records and shows its own figures: money the treasurer holds = everything paid in − everything given out.

Members' ID numbers and the chama's money are private to the chama: only the owner and administrators get chama
permissions by default. Managers, read-only staff and other roles get them only when granted one by one.

## Rules

- **Schedule.** Contributions fall on the first contribution date and then every day, week or month after it. A
  monthly chama starting on the 31st falls on the last day of shorter months. Frequency and the first date cannot
  change once contributions have started; the amount, grace days and fine can, and apply to later contributions only.
- **Who has paid.** Each member owes each contribution from the day they joined until the day after they leave.
  A payment pays the member's oldest unpaid contributions first, then unpaid fines, then up to 12 contributions ahead.
- **Fines.** Once a contribution's deadline (its date + the grace days) has passed, the fine rule is applied to it
  exactly once: if less than the full contribution was paid on or before the deadline, the chama's fine at that moment
  is charged. Contributions that fell due before the chama (or a member) was added are never fined. If a payment that
  was made on time is recorded after the fine, the fine is cancelled automatically. The treasurer can waive a fine
  with a reason.
- **Excuses.** A member who says they will pay late (in advance or before the deadline) gives a reason and a date
  they promise to pay by (up to 90 days later). They are fined only if they have not paid in full by that date.
- **Turns.** In a rotating chama, a turn is one or more contributions (`periods_per_round`). Members receive the
  money in turn order, once per cycle; the order can be changed and a payout can go to a different member (a swap),
  which the schedule then follows. Payouts are recorded in turn order and only the latest can be reversed.
- **Who receives next.** A chama chooses either *in the order listed* or *the members agree who receives next*. A
  common chama: everyone gives 100 every day, and after a week (7 contributions per turn) one member receives; the
  members then agree who receives the next week. The treasurer records the agreed member (with a note) under
  Turns, or picks the first receiver at set-up. Only members who have not yet received in the current round of
  turns can be chosen; each member receives once before anyone receives again. In listed order, an agreement lets
  a member go next out of order. When the members agree each turn, the money cannot be given out until the next
  receiver is recorded. The agreement is cleared once that turn is given out.
- **Pausing.** The schedule can be paused from a day (also one already past, but not before the last contribution paid or
  turn given out) with or without a day to start again. No contribution falls in a pause; every later contribution and
  turn moves forward, keeping its place in the order, so money paid ahead counts for the first contributions after it.
  Contributions already recorded as owed inside the pause are removed. What was owed before it stays owed, and is not
  fined if its deadline had not passed. Starting again from a past day makes those days owed without fines. Pauses are
  kept in `Chama.pauses`; all dates go through `period_date` / `period_index`, which skip them.
- **Deleting.** The whole chama, with its members, payments, payouts and fines, can be deleted for good by the owner or an
  administrator, who types its name. Only the activity log keeps that it existed and what it held.
- **Corrections.** Inside a chama no money record is deleted. A payment or payout entered by mistake is reversed with a reason, and is undone
  as if it never happened. Reversing a payment takes its money out of what the chama holds, makes the member owe what
  it paid again (contributions and fines), and re-applies the fine rule to each contribution it paid: one now unpaid
  past its deadline is fined, and a fine it cancelled for being paid on time comes back. A payment whose money has
  already been given out is reversed only after that payout. Reversed entries leave the money record's lists and
  stay on record behind **Show reversed**. Changes are written to the audit log.

## API (`/api/v1/chama/`)

| Path | Use |
| --- | --- |
| `setup/` | GET whether the business can set up a chama; POST to set one up (turns the module on) |
| `` (root) | GET every chama at a glance |
| `<id>/` | GET the full chama (board, members, turns, fines, excuses, money record); PATCH its rules |
| `<id>/pause/`, `<id>/resume/` | POST `{from_date, resume_on, reason}`; POST `{on}` |
| `<id>/delete/` | POST `{name}`: delete the chama and everything in it |
| `<id>/members/`, `<id>/members/<m>/`, `.../leave/` | add, change, see a statement, or record a member leaving |
| `<id>/turns/` | POST `{order: [member ids]}` |
| `<id>/next-receiver/` | POST `{member, note}` the member agreed to receive next; `{member: null}` clears it |
| `<id>/payments/`, `payments/<p>/reverse/` | money in, and its correction |
| `<id>/excuses/` | POST `{member, period_date, pay_by, reason}` |
| `dues/<d>/waive-fine/` | waive a fine with a reason |
| `<id>/payouts/`, `payouts/<p>/reverse/` | money given out, and its correction |
