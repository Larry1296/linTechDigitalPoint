"""The business's investment accounts month by month (2026-12-29, owner: "look at CIC business account, that is the money
the business has, and i want clear calculation every month… keep track of everything, like which money was withdrawn
where did what").

Each month: what the accounts held at its start, everything that came in, everything that left and where it went, and
what they held at its end. Money taken out to spend is followed to what it paid (set_aside.py); what nothing accounts for
is said to be unexplained. Beside it, the profit: made, gone to the owner, and still held as money. Read only."""
from decimal import Decimal

from django.db.models import Sum
from django.db.models.functions import TruncMonth
from rest_framework.exceptions import ValidationError

from .investments import MOVE, SIGN, SPENT, TO_FLOAT, _owner_moves, business_split
from .models import CashEntry, Investment, InvestmentMovement
from .set_aside import to_spend

ZERO = Decimal("0")
# What money coming in or leaving was, in the order the month lists them.
IN = {"sales": "From sales", "own": "Your own money put in", "interest": "Interest earned", "moved_in": "Moved from another account"}
OUT = {"you": "To you", "float": "Into the M-Pesa float", "stock": "Paid suppliers for stock", "cost": "Paid running costs",
       "spend": "Taken out to spend", "correction": "Correction: recorded but never sent", "moved": "Moved to another account", "fee": "Charges and losses"}


def purpose(text):
    """What the business's money is taken out for, tidied; refused when it says nothing: it is how the money is followed."""
    text = " ".join(str(text or "").split())
    if sum(ch.isalpha() for ch in text) < 4:
        raise ValidationError({"note": "Say what the money is for, e.g. “Stock from Lycom” or “School fees for me”."})
    return text[:500]


def _line(movement, uses, waiting):
    """(group, label, detail, unexplained) of one movement of a business account."""
    key, note = movement.idempotency_key, movement.note
    if movement.kind == InvestmentMovement.INTEREST:
        return "interest", IN["interest"], note, ZERO
    if movement.kind == InvestmentMovement.FEE:
        return "fee", OUT["fee"], note, ZERO
    if movement.kind == InvestmentMovement.DEPOSIT:
        group = "moved_in" if key.startswith(MOVE) else "own" if movement.source == "CAPITAL" else "sales"
        return group, IN[group], note, ZERO
    if key.startswith(MOVE):
        to = InvestmentMovement.objects.filter(idempotency_key=f"{key.rpartition(':')[0]}:in").select_related("investment").first()
        group = "you" if to and to.investment.holder == Investment.OWN else "moved"
        return group, f"Moved to {to.investment.name}" if to else OUT[group], note, ZERO
    if key.startswith(TO_FLOAT):
        return "float", OUT["float"], note, ZERO
    if key.startswith(SPENT):
        return "cost", OUT["cost"], note, ZERO
    if movement.purchase_id:
        return "stock", OUT["stock"], note, ZERO
    if not movement.entry_id:
        return "you", "Taken by you", note, ZERO
    if key.startswith(("fund-check:", "cic-not-sent-")):  # put right after a check: the money never left the drawer
        return "correction", OUT["correction"], note, ZERO
    spent = uses.get(movement.pk, [])
    left = waiting.get(movement.pk, ZERO)
    rest = max(movement.amount - sum((amount for amount, _ in spent), ZERO) - left, ZERO)
    detail = [f"{amount:,.2f}: {what}" for amount, what in spent]
    if left:
        detail.append(f"{left:,.2f} not spent or recorded yet")
    if rest:
        detail.append(f"{rest:,.2f} with nothing recorded against it")
    group = "float" if spent and not left and not rest and all("M-Pesa agency" in what for _, what in spent) else "spend"
    return group, OUT[group], " · ".join(part for part in (note, *detail) if part), left + rest


def _to_owner():
    """{month: amount} of the business's money that went to the owner: taken from its drawer, till or bank, taken from or
    moved out of its accounts; and {month: amount} of the owner's own money put into it through an account."""
    taken, put = {}, {}
    drawn = CashEntry.objects.filter(kind="DRAWING").annotate(month=TruncMonth("occurred_at")).values("month").annotate(total=Sum("amount"))
    for row in drawn.order_by():
        month = row["month"].date().replace(day=1)
        taken[month] = taken.get(month, ZERO) - row["total"]
    for day, _, debit, credit in _owner_moves():
        month = day.replace(day=1)
        taken[month] = taken.get(month, ZERO) + debit
        put[month] = put.get(month, ZERO) + credit
    return taken, put


def business_statement():
    from apps.inventory.dashboard import accrual_totals, pnl_rows, whole
    from datetime import date
    accounts = list(Investment.objects.filter(holder=Investment.BUSINESS, removed_at__isnull=True).order_by("pk"))
    uses = {}
    waiting = {row["id"]: row["left"] for row in to_spend(uses=uses)}
    movements = (InvestmentMovement.objects.filter(investment__in=accounts, reversed_at__isnull=True)
                 .select_related("investment").order_by("occurred_on", "pk"))
    rows = pnl_rows(date(1900, 1, 1), date(9999, 12, 31))
    units = whole(["SHOP", "CYBER", "MPESA", "MKOPA"], True)
    earned = {}
    for month in {row["date"].replace(day=1) for row in rows}:
        earned[month] = accrual_totals([row for row in rows if row["date"].replace(day=1) == month], units)["profit"]
    taken, put = _to_owner()
    by_month = {}
    for movement in movements:
        by_month.setdefault(movement.occurred_on.replace(day=1), []).append(movement)
    balance, months = ZERO, []
    for month in sorted(set(by_month) | set(earned) | set(taken)):
        opening, lines, came, went, unexplained = balance, [], {}, {}, ZERO
        for movement in by_month.get(month, []):
            group, label, detail, missing = _line(movement, uses, waiting)
            amount = SIGN[movement.kind] * movement.amount
            balance += amount
            side = came if amount > 0 else went
            side[group] = side.get(group, ZERO) + abs(amount)
            unexplained += missing
            lines.append({"id": movement.pk, "on": movement.occurred_on, "account": movement.investment.name, "amount": amount,
                          "label": label, "detail": detail, "unexplained": missing, "balance": balance})
        months.append({"month": month, "opening": opening, "closing": balance,
                       "came": [{"label": IN[key], "amount": came[key]} for key in IN if key in came],
                       "went": [{"label": OUT[key], "amount": went[key]} for key in OUT if key in went],
                       "unexplained": unexplained, "profit": earned.get(month, ZERO), "to_you": taken.get(month, ZERO),
                       "own_put_in": put.get(month, ZERO), "lines": lines})
    return {"accounts": [account.name for account in accounts], "balance": balance, "months": months[::-1],
            "profit": where_the_profit_is(sum(earned.values(), ZERO), taken, put)}


def where_the_profit_is(made, taken=None, put=None):
    """Since the start: the profit made, what of the business's money went to the owner, what the owner put in, and the
    profit still held as money in the business's drawer, till, bank and accounts."""
    if taken is None:
        taken, put = _to_owner()
    return {"made": made, "to_you": sum(taken.values(), ZERO), "own_put_in": sum(put.values(), ZERO),
            "held": business_split()["profit"]}
