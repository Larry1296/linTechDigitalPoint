"""Money taken out of an investment to be spent (2026-12-21, owner: "i cannot withdraw from investment just to invest
again"). It lands in the business's drawer, till, bank or other money, and until it is spent it is kept apart from what
was sold: it is never "not invested yet", and the forms that spend money offer it first.

Nothing extra is stored but which withdrawal a payment was made from (CashEntry.spends), when it was chosen. The rest is
read from the cash book day by day: money paid out of a place (running costs, suppliers, loans, the M-Pesa agency) uses
up what was taken out into it, oldest first, whichever form recorded it; money put into an investment takes what was sold
first; and no more can be waiting than its place holds. Undoing a payment or a withdrawal corrects itself.
"""
from collections import Counter, defaultdict
from decimal import Decimal

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import CashEntry, InvestmentMovement

ZERO = Decimal("0")
PLACES = ("CASH", "MPESA", "BANK", "OTHER")
SPENDING = {"EXPENSE", "PURCHASE", "LOAN", "TRANSFER"}
INTO = "put into the business, in "  # added to the note of the owner's own money taken out into the business (move())


def _direct(key):
    """Money that came into "other money" only to pay something in the same moment: never waiting to be spent."""
    return (key.startswith(("paidfrom:", "owner-pays:", "investment:paidfrom:", "investment:expense:", "investment:agency-float:"))
            or (key.startswith("investment:") and key.endswith(":investment")))


def _group(method, unit, separate):
    return (method, unit if method == "CASH" and separate else None)


def to_spend(at=None, uses=None):
    """Money taken out and not spent yet at ``at`` (now when None), oldest first: [{"id", "account", "on", "for",
    "amount", "left", "method", "unit"}]. A ``uses`` dict is filled with what each withdrawal (by its id) went on:
    [(amount, the payment's words)]."""
    from .money_mode import separate_cash
    moves = (InvestmentMovement.objects.filter(kind=InvestmentMovement.WITHDRAWAL, reversed_at__isnull=True, purchase__isnull=True,
                                               charge_of__isnull=True, entry__amount__gt=0, entry__reversal__isnull=True,
                                               entry__account__payment_method__in=PLACES)
             .select_related("investment", "entry__account").order_by("entry__occurred_at", "pk"))
    if at:
        moves = moves.filter(entry__occurred_at__lte=at)
    # A check against the fund that found the money was never sent (it is still in the drawer): it is what was sold.
    moves = [m for m in moves if not _direct(m.entry.source_key) and not m.idempotency_key.startswith("fund-check:")]
    if not moves:
        return []
    separate = separate_cash()
    book = CashEntry.objects.filter(account__payment_method__in=PLACES, reversal__isnull=True, reversal_of__isnull=True)
    if at:
        book = book.filter(occurred_at__lte=at)
    left = {m.pk: m.entry.amount for m in moves}
    for pk, amount, words in book.filter(spends__isnull=False).values_list("spends_id", "amount", "reference"):
        if pk in left:
            if uses is not None:
                uses.setdefault(pk, []).append((min(left[pk], -amount), words))
            left[pk] = max(left[pk] + amount, ZERO)
    by_entry = {m.entry_id: m for m in moves}
    first = timezone.localdate(moves[0].entry.occurred_at)
    holds, queue, days, direct = defaultdict(lambda: ZERO), defaultdict(list), defaultdict(list), Counter()
    rows = book.order_by("occurred_at", "pk").values_list("pk", "account__payment_method", "business_unit", "occurred_at", "kind", "amount",
                                                          "source_key", "spends_id", "reference")
    words = {}
    for pk, method, unit, when, kind, amount, key, spends, reference in rows.iterator():
        words[pk] = reference
        day = timezone.localdate(when)
        if day < first:
            holds[_group(method, unit, separate)] += amount
            continue
        if method == "OTHER" and amount > 0 and _direct(key):
            direct[amount] += 1
        days[day].append((pk, _group(method, unit, separate), kind, amount, spends))

    def use(group, amount, what=None):
        for pk in queue[group]:
            used = min(left[pk], amount)
            if used and what is not None and uses is not None:
                uses.setdefault(pk, []).append((used, what))
            left[pk] -= used
            amount -= used

    for day in sorted(days):
        # Within a day the times are not to be relied on (an earlier day's record is kept at noon), so what was taken out
        # comes first, then what was spent, then the check against what the place holds at the day's end.
        for pk, group, kind, amount, spends in days[day]:
            holds[group] += amount
            if pk in by_entry:
                queue[group].append(by_entry[pk].pk)
        for pk, group, kind, amount, spends in days[day]:
            if amount >= 0 or kind not in SPENDING or spends:
                continue
            if group[0] == "OTHER" and direct[-amount]:
                direct[-amount] -= 1
                continue
            use(group, -amount, words[pk])
        for group in list(queue):
            over = sum((left[pk] for pk in queue[group]), ZERO) - max(holds[group], ZERO)
            if over > 0:
                use(group, over)
    return [{"id": m.pk, "account": m.investment.name, "on": m.occurred_on, "for": m.note.split(INTO)[0].strip(" ·"),
             "amount": m.entry.amount, "left": left[m.pk], "method": m.entry.account.payment_method, "unit": m.entry.business_unit}
            for m in moves if left[m.pk] > 0]


def by_place(at=None):
    """{(method, part): amount} of to_spend()."""
    result = {}
    for row in to_spend(at):
        key = (row["method"], row["unit"])
        result[key] = result.get(key, ZERO) + row["left"]
    return result


def chosen(movement_id, unit):
    """(withdrawal, place) a payment is made from, checked before anything is recorded."""
    from .investments import PLACE_WORDS
    from .money_mode import separate_cash
    row = next((r for r in to_spend() if r["id"] == int(movement_id)), None)
    if not row:
        raise ValidationError("That money taken out of the investment is already spent or was undone. Choose where the money came from.")
    if row["method"] == "CASH" and separate_cash() and row["unit"] != unit:
        raise ValidationError(f"That money is in another part's cash drawer, not in {PLACE_WORDS['CASH']} this is paid from.")
    return InvestmentMovement.objects.get(pk=row["id"]), row["method"]
