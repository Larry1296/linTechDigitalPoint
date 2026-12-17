"""What it costs to buy float, e.g. 50 or 100 on a top-up of 20,000 (2026-12-17, owner: "the cash drawer should deduct
20k plus 50 transaction cost"). The float goes up by the top-up; the cost leaves the same source on top of it and is a
running cost of the M-Pesa agency, so it lowers the agency's profit.

It is an expense paid out of the agency's cash (accounting/paid_from.py). When the top-up came from another part's money
or from outside the business, the cost is first brought in from there as cash, so the agency's drawer ends where it was:
another part is owed the top-up and its cost, and the owner's own pocket put in both.
Undoing the top-up undoes its cost; correcting it records the cost again, changed or not.
"""
from decimal import Decimal, InvalidOperation

from rest_framework.exceptions import ValidationError

COST = "float-cost:"  # float-cost:<top-up id>, the expense's key
BROUGHT_IN = "float-cost-in:"  # the cash brought in for it, when it was not the agency's own
CATEGORY = "Float transaction cost"


def parse(value):
    """The cost as typed; nothing typed is no cost."""
    if value is None or str(value).strip() == "":
        return Decimal("0")
    try:
        cost = Decimal(str(value).strip().replace(",", "")).quantize(Decimal("0.01"))
    except InvalidOperation as exc:
        raise ValidationError("Enter the transaction cost as an amount, e.g. 50.") from exc
    if not cost.is_finite() or cost < 0:
        raise ValidationError("The transaction cost cannot be less than zero.")
    return cost


def _standing(pks):
    """The expenses of these top-ups' costs that were not cancelled."""
    from apps.accounting.models import Expense, JournalEntry
    found = list(Expense.objects.filter(idempotency_key__in=[f"{COST}{pk}" for pk in pks]))
    cancelled = set(JournalEntry.objects.filter(source_key__in=[f"expense-cancel:{e.pk}" for e in found]).values_list("source_key", flat=True))
    return [e for e in found if f"expense-cancel:{e.pk}" not in cancelled]


def costs(pks):
    """{top-up id: its cost}, only those that had one."""
    return {int(e.idempotency_key[len(COST):]): e.amount for e in _standing(pks)}


def record(entry, cost, user):
    from apps.accounting.models import ExpenseCategory
    from apps.accounting.services import record_expense
    from .services import post_transaction
    if not cost:
        return
    words = f"Transaction cost of the {entry.amount:,.2f} float top-up"
    if entry.paid_by != "DRAWER":
        post_transaction(session=entry.session, transaction_type="CASH_REBALANCE", transaction_amount=cost, user=user, paid_by=entry.paid_by,
                         idempotency_key=f"{BROUGHT_IN}{entry.pk}", notes=f"For the {words[0].lower()}{words[1:]}", occurred_at=entry.occurred_at)
    category, _ = ExpenseCategory.objects.get_or_create(name=CATEGORY)
    record_expense(user=user, category=category, unit="MPESA", method="OTHER", source="AGENCY_CASH", amount=cost, description=words,
                   key=f"{COST}{entry.pk}", paid_at=entry.occurred_at)


def undo(entry, user, reason):
    """The top-up is being undone: so is its cost."""
    from apps.accounting.services import cancel_expense
    for expense in _standing([entry.pk]):
        cancel_expense(expense=expense, user=user, reason=reason)


def send_back(expense, user, reason):
    """The cost was cancelled (with its top-up, or on the Expenses page): cash brought in for it goes back too."""
    from .models import MpesaTransaction
    from .services import reverse_transaction
    if not (expense.idempotency_key or "").startswith(COST):
        return
    key = f"{BROUGHT_IN}{expense.idempotency_key[len(COST):]}"
    for cash in MpesaTransaction.objects.filter(idempotency_key=key, reversal__isnull=True):
        reverse_transaction(original=cash, user=user, idempotency_key=f"{key}:undo", reason=reason, allow_cost=True)
