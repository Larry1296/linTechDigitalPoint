"""Where the money for a cost came from, when it was not the drawer, till or bank (2026-12-01, owner: "when i spent
money, it can either be from mpesa float or cash, business money drawer or i can withdrawal from either business account
or personal account so the affected account reduces automatically").

The cost is paid through "other money" and that money comes from the source at the same moment, so "other money" is
left as it was and only the source goes down:
- AGENCY_FLOAT / AGENCY_CASH: taken out of the M-Pesa agency's float or drawer through the open shift (an EXPENSE
  agency transaction), so the shift expects that much less at its count. Books: Dr owner capital / Cr agency float or
  cash (the shift's own entry), then Dr other money / Cr owner capital, so overall Dr cost / Cr agency.
- INVESTMENT, the business's account: the business's money taken out of it (Dr other money / Cr investments).
- INVESTMENT, the owner's own account: the owner's own money taken out of it (out of the books) and put into the
  business to pay the cost (Dr other money / Cr owner capital): profit goes down by the cost, the owner's stake up.
Cancelling the expense puts the money back where it came from.
"""
from decimal import Decimal

from django.utils import timezone
from rest_framework.exceptions import ValidationError

AGENCY = {"AGENCY_FLOAT", "AGENCY_CASH"}
SOURCES = AGENCY | {"INVESTMENT"}
TAG = "paidfrom:"  # paidfrom:<expense id>:<payment key>, on the agency transaction, investment withdrawal and cash entry


def tag(expense, key):
    return f"{TAG}{expense.pk}:{key}"[:100]


def check(source, investment_id, user):
    """Refuse a source before anything is recorded."""
    if source not in SOURCES:
        raise ValidationError("Choose where the money came from.")
    if source == "INVESTMENT":
        from apps.tenancy.permissions import has_business_permission
        if not user or not has_business_permission(user, "accounting.add_investmentmovement"):
            raise ValidationError("You are not allowed to take money out of investments. Pay from cash, M-Pesa or bank instead.")
        if not investment_id:
            raise ValidationError("Choose the account the money came out of.")


def take(*, expense, amount, source, investment_id=None, key, user, at):
    """Take ``amount`` out of ``source`` at ``at`` to pay ``expense`` (already paid through "other money")."""
    from .investments import BUSINESS_MONEY, OWNER, business_value, move, own_value
    from .models import Investment, InvestmentMovement
    from .services import post
    label = tag(expense, key)
    words = f"To pay: {expense.description}"[:160]
    if source in AGENCY:
        from apps.mpesa.models import MpesaSession
        from apps.mpesa.services import post_transaction, session_balances
        shift = MpesaSession.objects.filter(status=MpesaSession.OPEN).order_by("-opened_at").first()
        if not shift:
            raise ValidationError("No M-Pesa shift is open. Open today's shift first: money taken from the agency goes through it, "
                                  "so its count stays right.")
        cash, electronic = session_balances(shift)
        side = "cash" if source == "AGENCY_CASH" else "float"
        has = cash if source == "AGENCY_CASH" else electronic
        if amount > has:
            raise ValidationError(f"The agency's {side} is only {has:,.2f}, less than {amount:,.2f}.")
        post_transaction(session=shift, transaction_type="EXPENSE", transaction_amount=amount, user=user, idempotency_key=label,
                         notes=words, cash_delta=-amount if source == "AGENCY_CASH" else 0, float_delta=-amount if source == "AGENCY_FLOAT" else 0,
                         occurred_at=at)
        post(unit=expense.business_unit, method="OTHER", amount=amount, kind="OPENING", key=label, user=user, occurred_at=at,
             reference=f"From the M-Pesa agency's {side}: {expense.description}"[:160], branch=expense.branch)
        return
    investment = Investment.objects.filter(pk=investment_id, removed_at__isnull=True).first()
    if not investment:
        raise ValidationError("Choose the account the money came out of.")
    day = timezone.localtime(at).date()
    if investment.holder == Investment.BUSINESS:
        if amount > business_value(investment):
            raise ValidationError(f"{investment.name} only holds {max(business_value(investment), Decimal('0')):,.2f} of the business's money "
                                  "as far as the app knows. If the statement shows more, record the interest first.")
        move(investment=investment, user=user, kind=InvestmentMovement.WITHDRAWAL, amount=amount, source=BUSINESS_MONEY, place="OTHER",
             unit=expense.business_unit, key=label, occurred_on=day, note=words)
        return
    if amount > own_value(investment):
        raise ValidationError(f"{investment.name} only holds {max(own_value(investment), Decimal('0')):,.2f} of your own money as far as the app "
                              "knows. If the statement shows more, record the interest first.")
    move(investment=investment, user=user, kind=InvestmentMovement.WITHDRAWAL, amount=amount, source=OWNER, key=label, occurred_on=day,
         note=f"{words} (your own money, put into the business)"[:1000])
    post(unit=expense.business_unit, method="OTHER", amount=amount, kind="OPENING", key=label, user=user, occurred_at=at,
         reference=f"Your own money from {investment.name}: {expense.description}"[:160], branch=expense.branch)


def ready_to_undo(expense):
    """Refuse cancelling when money taken from the agency can no longer go back (its shift has closed)."""
    from apps.mpesa.models import MpesaSession, MpesaTransaction
    for agency in MpesaTransaction.objects.filter(idempotency_key__startswith=f"{TAG}{expense.pk}:", reversal__isnull=True):
        if agency.session.status != MpesaSession.OPEN:
            raise ValidationError("This cost was paid from the M-Pesa agency during a shift that has closed, so its cash or float can no "
                                  "longer change. If it was wrong, record the difference on the M-Pesa page.")


def put_back(expense, user, reason):
    """Cancelling the expense: the money goes back where it came from."""
    from apps.mpesa.models import MpesaTransaction
    from apps.mpesa.services import reverse_transaction
    from .investments import undo
    from .models import CashEntry, InvestmentMovement
    from .services import reverse
    prefix = f"{TAG}{expense.pk}:"
    for agency in MpesaTransaction.objects.filter(idempotency_key__startswith=prefix, transaction_type="EXPENSE", reversal__isnull=True):
        reverse_transaction(original=agency, user=user, idempotency_key=f"{agency.idempotency_key}:undo"[:100], reason=reason, allow_expense=True)
    for entry in CashEntry.objects.filter(source_key__startswith=prefix, kind="OPENING", reversal_of__isnull=True):
        if not CashEntry.objects.filter(reversal_of=entry).exists():
            reverse(entry=entry, user=user, reason=reason)
    for movement in InvestmentMovement.objects.filter(idempotency_key__startswith=prefix, reversed_at__isnull=True):
        undo(movement=movement, user=user, reason=f"The expense it paid was cancelled: {reason}")


def source_of(expense):
    """Where the money for the expense came from, in words, or "" for the drawer, till or bank."""
    from apps.mpesa.models import MpesaTransaction
    from .models import InvestmentMovement
    prefix = f"{TAG}{expense.pk}:"
    agency = MpesaTransaction.objects.filter(idempotency_key__startswith=prefix, transaction_type="EXPENSE").first()
    if agency:
        return "the M-Pesa agency's cash" if agency.cash_delta else "the M-Pesa float"
    movement = (InvestmentMovement.objects.filter(idempotency_key__startswith=prefix).select_related("investment").first()
                or _old_investment(expense))
    if movement:
        return f"{movement.investment.name} ({'your own money' if movement.whose == 'OWNER' else 'the business account'})"
    return ""


def _old_investment(expense):
    from .investments import cost_paid_from
    return cost_paid_from(expense)
