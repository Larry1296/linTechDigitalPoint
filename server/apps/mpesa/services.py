from apps.tenancy.transactions import lock_business
from apps.tenancy.permissions import has_business_permission, is_business_manager, is_employee
from decimal import Decimal
from uuid import uuid4

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.core.models import AuditLog

from .models import MpesaCommissionEntry, MpesaReconciliation, MpesaSession, MpesaTransaction


# Float top-ups and cash rebalances move the business's money into the agency, and money returned to another part moves
# it back out: only the owner records them.
OWNERS_MOVES = {"FLOAT_TOPUP", "CASH_REBALANCE", "PART_RETURN"}


def on_shift(user, session):
    """Whether ``user`` works on ``session``: its operator, an owner or manager, or an employee, who records on the
    shift the owner opened and closes it at the end of the day."""
    return session.operator_id == user.id or is_business_manager(user) or is_employee(user)


def amount(value):
    parsed = Decimal(str(value)).quantize(Decimal("0.01"))
    if parsed <= 0:
        raise ValidationError("Amount must be positive.")
    return parsed


COMMISSION_READ = {"CUSTOMER_DEPOSIT", "CUSTOMER_WITHDRAWAL", "AIRTIME_SALE"}


def commission_reading(transaction_type, value):
    """The commission balance read off the agent line after a deposit, withdrawal or airtime sale; None if not given."""
    if transaction_type not in COMMISSION_READ:
        return None
    return parse_reading(value)


def parse_reading(value):
    """A commission balance as typed (commas allowed); None if not given."""
    if value in (None, ""):
        return None
    try:
        parsed = Decimal(str(value).replace(",", "").strip()).quantize(Decimal("0.01"))
    except Exception:
        raise ValidationError("Enter the commission balance as a number, e.g. 1250.50.")
    if parsed < 0:
        raise ValidationError("The commission balance cannot be below zero.")
    return parsed


def audit(action, obj, user, before=None, after=None):
    AuditLog.objects.create(action=action, object_type=obj.__class__.__name__, object_id=str(obj.pk), user=user, before=before or {}, after=after or {})


# Kenyan notes counted one by one; coins are entered as a single amount.
NOTES = (1000, 500, 200, 100, 50)


def count_cash(count):
    """Validates a note-and-coin count and returns it normalised with its total."""
    if not isinstance(count, dict):
        raise ValidationError("Send the cash count as note counts and a coins amount.")
    unknown = set(count) - {str(note) for note in NOTES} - {"coins"}
    if unknown:
        raise ValidationError(f"Unknown cash denomination: {', '.join(sorted(unknown))}.")
    normalised, total = {}, Decimal("0")
    for note in NOTES:
        raw = count.get(str(note)) or 0
        try:
            pieces = int(str(raw))
        except ValueError:
            raise ValidationError(f"Enter a whole number of {note} notes.")
        if pieces < 0:
            raise ValidationError(f"The number of {note} notes cannot be negative.")
        normalised[str(note)] = pieces
        total += note * pieces
    try:
        coins = Decimal(str(count.get("coins") or 0)).quantize(Decimal("0.01"))
    except ArithmeticError:
        raise ValidationError("Enter the coins total as an amount.")
    if not coins.is_finite() or coins < 0:
        raise ValidationError("The coins total cannot be negative.")
    normalised["coins"] = str(coins)
    return normalised, total + coins


def counted_cash(cash, count):
    """The cash figure to record: the counted total when notes were counted, which must agree with any typed amount."""
    if not count:
        return Decimal(str(cash)), {}
    normalised, total = count_cash(count)
    if cash not in (None, "") and Decimal(str(cash)) != total:
        raise ValidationError(f"The notes and coins add up to {total}, not {cash}.")
    return total, normalised


def session_balances(session):
    totals = session.transactions.aggregate(cash=Sum("cash_delta"), float=Sum("float_delta"))
    return (
        session.opening_cash + (totals["cash"] or Decimal("0")),
        session.opening_float + (totals["float"] or Decimal("0")),
    )


@transaction.atomic
def open_session(*, outlet, operator, opening_cash, opening_float, notes="", cash_count=None, difference_reason="", commission=None,
                 commission_balance=None):
    """A new shift, opened with the cash and float counted now. They should match what the previous shift closed with;
    any difference needs a reason, except commission Safaricom paid into the float in between, which is recorded as
    commission (``commission``: {"period": month, "amount": ...}) so it counts as income. ``commission_balance`` is
    the commission balance on the agent line now, the reading the shift's first transaction is measured from.

    The business has one shift open at a time: everyone on the agent desk, the owner and the employee, carries on with
    it until it is closed. It runs the day, from 6 am to 11 pm (week_shift.py)."""
    from .week_shift import check_opening
    check_opening()
    lock_business()  # two people pressing Open at once still open one shift
    current = MpesaSession.objects.select_for_update().select_related("operator").filter(status=MpesaSession.OPEN).first()
    if current:
        raise ValidationError(f"A shift is already open (opened by {current.operator.get_full_name() or current.operator.username} on "
                              f"{timezone.localtime(current.opened_at):%d %b at %H:%M}). Carry on with it, or close it before opening another.")
    cash, count = counted_cash(opening_cash, cash_count)
    electronic_float = Decimal(str(opening_float))
    reading = parse_reading(commission_balance)
    if cash < 0 or electronic_float < 0:
        raise ValidationError("Opening balances cannot be negative.")
    from .commission import previous_close
    last = previous_close(outlet)
    carried_cash, carried_float = (last.closing_cash_actual, last.closing_float_actual) if last else (None, None)
    if last and electronic_float <= carried_float:
        commission = None  # the float did not go up, so none of it is commission: the difference reason covers the change
    earned = amount(commission.get("amount")) if commission else Decimal("0")
    if last and earned > 0 and earned > electronic_float - carried_float:
        raise ValidationError(f"The float is {max(electronic_float - carried_float, Decimal('0')):,.2f} more than the last shift closed with "
                              f"({carried_float:,.2f}), so at most that much of it can be Safaricom's commission.")
    difference_reason = str(difference_reason or "").strip()
    if is_employee(operator):
        # An employee counts blind: they never see what the last shift closed with, so a difference is recorded for the
        # owner to check instead of being asked about.
        commission = None
        if last and (cash != carried_cash or electronic_float != carried_float):
            difference_reason = difference_reason or f"Counted by {operator.get_full_name() or operator.username}: differs from the last close, for the owner to check."
    if last and (cash != carried_cash or electronic_float - earned != carried_float) and not difference_reason:
        raise ValidationError(f"The last shift closed with cash {carried_cash:,.2f} and float {carried_float:,.2f}, but you counted cash "
                              f"{cash:,.2f} and float {electronic_float:,.2f}. Say why they differ (for example money taken out or "
                              "brought in overnight), or record commission Safaricom paid into the float.")
    session = MpesaSession.objects.create(outlet=outlet, operator=operator, opening_cash=cash, opening_float=electronic_float, opened_at=timezone.now(), notes=notes,
                                     opening_cash_count=count, carried_cash=carried_cash, carried_float=carried_float,
                                     opening_difference_reason=difference_reason, opening_commission_balance=reading)
    from .week_shift import schedule
    schedule(session)  # the shift is the day's, to 11 pm
    audit("MPESA_SESSION_OPENED", session, operator, after={"cash": str(cash), "float": str(electronic_float), "carried_cash": str(carried_cash),
                                                           "carried_float": str(carried_float), "reason": difference_reason,
                                                           "commission_balance": None if reading is None else str(reading)})
    if commission:
        from .commission import record
        record(outlet=outlet, user=operator, period=commission.get("period"), amount=earned, reference=commission.get("reference", ""),
               settlement="OPENING_FLOAT", key=commission.get("idempotency_key") or f"opening-commission:{session.pk}",
               notes=commission.get("notes", ""), session_id=session.pk)
    return session


# Airtime is sent from the float. What comes back depends on how the customer paid: cash into the drawer, M-Pesa into
# the same agent line (back into the float, so nothing changes), or M-Pesa to another number such as a till, which
# is outside the agency: the float goes down and that money is no longer counted here.
AIRTIME_PAYMENTS = {"CASH": lambda value: (value, -value), "MPESA_FLOAT": lambda value: (Decimal("0"), Decimal("0")),
                    "MPESA_OTHER": lambda value: (Decimal("0"), -value)}
# A float top-up is either cash from the agency drawer turned into float (cash down, float up), or new money from
# outside the agency, such as the owner's own M-Pesa or bank, which adds to the float and leaves the drawer alone.
TOPUP_SOURCES = {"DRAWER": lambda value: (-value, value), "OUTSIDE": lambda value: (Decimal("0"), value)}
# Each part of the business keeps its own money. Float or cash added to the agency can also come from another part's
# money ("SHOP:CASH" is the shop's money in the drawer, "CYBER:BANK" cyber's in the bank, ...): the agency gains it and
# that part's money goes down by the same amount (a TRANSFER in the cash book). From outside the business (the owner's
# pocket, a loan) nothing of the business's goes down: it is the owner's money put in.
PART_SOURCES = {f"{part}:{place}" for part in ("SHOP", "CYBER") for place in ("CASH", "MPESA", "BANK", "OTHER")}
PLACE_WORDS = {"CASH": "cash in the drawer", "MPESA": "M-Pesa till", "BANK": "bank", "OTHER": "other place"}


def agency_sources():
    """Where float or cash for the agency can come from among the other parts' money: [{"value", "label", "available"}],
    each part's money in each of the owner's places now (from the cash book)."""
    from apps.accounting.money_check import places
    from apps.accounting.money_mode import business_parts, part_names
    parts, names, found = [p for p in business_parts() if p in ("SHOP", "CYBER")], part_names(), {}
    for place in places():
        for row in place["by_part"]:
            if row["unit"] in parts:
                key = f"{row['unit']}:{place['method']}"
                found[key] = found.get(key, Decimal("0")) + row["amount"]
    for part in parts:
        found.setdefault(f"{part}:CASH", Decimal("0"))
    return [{"value": key, "label": f"{names[key.split(':')[0]]}'s money: {PLACE_WORDS[key.split(':')[1]]}", "available": value}
            for key, value in sorted(found.items(), key=lambda item: (parts.index(item[0].split(":")[0]), list(PLACE_WORDS).index(item[0].split(":")[1])))]


# Another part's money brought into the agency (a float top-up or cash from "SHOP:CASH", ...) is that part's money lent
# to the agency, for when the float was low: the agency owes it back, and pays it back with PART_RETURN, out of its cash
# or its float, into any of that part's places. Owed = brought in less returned, leaving out anything reversed.
BORROWED = {"FLOAT_TOPUP", "CASH_REBALANCE"}


def owed_to_parts():
    """What the agency owes each other part for its money brought in: {"SHOP": Decimal, ...}, only parts owed something."""
    rows = MpesaTransaction.objects.filter(status=MpesaTransaction.POSTED, reversal__isnull=True,
                                           transaction_type__in=[*BORROWED, "PART_RETURN"]).exclude(paid_by="")
    owed = {}
    for kind, paid_by, value in rows.values_list("transaction_type", "paid_by", "amount"):
        if paid_by in PART_SOURCES:
            part = paid_by.split(":")[0]
            owed[part] = owed.get(part, Decimal("0")) + (value if kind in BORROWED else -value)
    return {part: value for part, value in owed.items() if value > 0}


def owed_rows():
    """For the M-Pesa desk: [{"part", "label", "amount", "moves": [...]}], each part owed and the moves behind it, newest first."""
    from apps.accounting.money_mode import part_names
    names, owed = part_names(), owed_to_parts()
    rows = []
    for part, value in owed.items():
        moves = MpesaTransaction.objects.filter(status=MpesaTransaction.POSTED, reversal__isnull=True, paid_by__startswith=f"{part}:",
                                                transaction_type__in=[*BORROWED, "PART_RETURN"]).order_by("-occurred_at", "-pk")[:20]
        rows.append({"part": part, "label": names.get(part, part.title()), "amount": value,
                     "moves": [{"id": m.pk, "type": m.transaction_type, "amount": m.amount, "occurred_at": m.occurred_at,
                                "place": PLACE_WORDS[m.paid_by.split(":")[1]], "returned": m.transaction_type == "PART_RETURN",
                                "agency_side": "float" if m.float_delta else "cash", "notes": m.notes} for m in moves]})
    return rows


def _source_available(source):
    return next((row["available"] for row in agency_sources() if row["value"] == source), Decimal("0"))


def deltas(transaction_type, value, *, cash_delta=None, float_delta=None, privileged=False, paid_by="", return_from="", already_in=False):
    if transaction_type == "AIRTIME_SALE":
        if paid_by not in AIRTIME_PAYMENTS:
            raise ValidationError("Choose how the customer paid for the airtime: cash or M-Pesa.")
        return AIRTIME_PAYMENTS[paid_by](value)
    if transaction_type == "CUSTOMER_DEPOSIT":
        return value, -value
    if transaction_type == "CUSTOMER_WITHDRAWAL":
        return -value, value
    if transaction_type == "FLOAT_TOPUP":
        if paid_by in PART_SOURCES:
            # Already in the float that was counted (it went in before it was recorded): only whose money it is changes.
            return Decimal("0"), Decimal("0") if already_in else value
        if paid_by not in TOPUP_SOURCES:
            raise ValidationError("Say where the float money came from: the agency's own drawer cash, another part's money, or outside the business.")
        return TOPUP_SOURCES[paid_by](value)
    if transaction_type == "PART_RETURN":
        if paid_by not in PART_SOURCES:
            raise ValidationError("Say which part the money goes back to, and into which of its places.")
        if return_from == "FLOAT":
            return Decimal("0"), -value
        if return_from == "CASH":
            return -value, Decimal("0")
        raise ValidationError("Say whether the money goes back out of the agency's cash or its float.")
    if transaction_type == "CASH_REBALANCE":
        if paid_by not in PART_SOURCES | {"OUTSIDE"}:
            raise ValidationError("Say where the cash came from: another part's money, or outside the business.")
        return value, Decimal("0")
    if transaction_type in {"ADJUSTMENT", "INVESTMENT", "COMMISSION", "EXPENSE"} and privileged:
        return Decimal(str(cash_delta)), Decimal(str(float_delta))
    raise ValidationError("Unsupported transaction type or insufficient permission.")


def normalise_phone(value):
    """A Kenyan mobile number as 2547XXXXXXXX or 2541XXXXXXXX, from 07…, 01…, +254… or 254…."""
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    if digits.startswith("0") and len(digits) == 10:
        digits = "254" + digits[1:]
    elif len(digits) == 9 and digits[0] in "17":
        digits = "254" + digits
    if len(digits) != 12 or not digits.startswith(("2547", "2541")):
        raise ValidationError("Enter the customer's M-Pesa number, e.g. 0712 345 678.")
    return digits


def customer_details(transaction_type, name, phone, id_number):
    """A deposit may record the customer's number and ID (or passport) number; both are optional, but checked when
    given. Airtime may record the number it was sent to. A withdrawal records only its amount, with the confirmation
    code added afterwards. A name is kept only if given."""
    name, id_number = " ".join(str(name or "").split())[:120], str(id_number or "").replace(" ", "").upper()
    if transaction_type == "AIRTIME_SALE":
        return name, normalise_phone(phone) if str(phone or "").strip() else "", ""
    if transaction_type != "CUSTOMER_DEPOSIT":
        return name, "", ""
    if id_number and not (4 <= len(id_number) <= 20 and id_number.isalnum()):
        raise ValidationError("An ID or passport number has 4 to 20 letters and digits. Leave it empty if the customer has none.")
    return name, normalise_phone(phone) if str(phone or "").strip() else "", id_number


@transaction.atomic
def record_commission_balance(*, session, user, value):
    """The commission balance read off the agent line now, during an open shift: the next transaction is measured from it."""
    session = MpesaSession.objects.select_for_update().get(pk=session.pk)
    if session.status != MpesaSession.OPEN:
        raise ValidationError("The shift is closed. Record the commission balance when the next shift opens.")
    reading = parse_reading(value)
    if reading is None:
        raise ValidationError("Enter the commission balance shown on the agent line.")
    session.commission_readings = [*session.commission_readings, {"at": timezone.now().isoformat(), "balance": str(reading), "by": user.pk}]
    session.save(update_fields=["commission_readings", "updated_at"])
    audit("MPESA_COMMISSION_BALANCE_READ", session, user, after={"balance": str(reading)})
    return session


@transaction.atomic
def post_transaction(*, session, transaction_type, transaction_amount, user, idempotency_key, provider_reference=None, customer_reference="", notes="", cash_delta=None, float_delta=None,
                     customer_name="", customer_phone="", customer_id_number="", paid_by="", commission_balance=None, return_from="", already_in_float=False,
                     occurred_at=None, transaction_cost=None):
    """``occurred_at``: when it happened, within the shift (now when not given). ``transaction_cost``: what buying the
    float cost on top of a float top-up, out of the same source (topup_cost.py)."""
    lock_business()
    if not idempotency_key:
        raise ValidationError("An idempotency key is required.")
    existing = MpesaTransaction.objects.filter(idempotency_key=idempotency_key).first()
    if existing:
        return existing, False
    session = MpesaSession.objects.select_for_update().select_related("outlet").get(pk=session.pk)
    if session.status != MpesaSession.OPEN:
        raise ValidationError("This M-Pesa session is closed.")
    from .week_shift import check_recording
    check_recording(session)
    privileged = is_business_manager(user)
    if not on_shift(user, session):
        raise ValidationError("You can only post to your assigned M-Pesa session.")
    if transaction_type in OWNERS_MOVES and is_employee(user):
        # Bringing float or cash into the agency moves the business's money between its places: the owner's to do.
        raise ValidationError("Only the business owner tops up the float, brings in cash or returns another part's money. Ask them to record it.")
    value = amount(transaction_amount)
    from . import topup_cost
    cost = topup_cost.parse(transaction_cost) if transaction_type == "FLOAT_TOPUP" else Decimal("0")
    customer = customer_details(transaction_type, customer_name, customer_phone, customer_id_number)
    provider_reference = (provider_reference or "").strip().upper() or None
    commission_balance = commission_reading(transaction_type, commission_balance)
    if transaction_type in ["FLOAT_TOPUP", "CASH_REBALANCE", "PART_RETURN", "ADJUSTMENT", "INVESTMENT", "COMMISSION", "EXPENSE"] and not privileged:
        raise ValidationError("Manager or Owner permission is required for balance adjustments.")
    # A correction to the money in operation: the reason is required, a reference only if there is one.
    if transaction_type == "ADJUSTMENT" and not notes.strip():
        raise ValidationError("Say why the money in operation is being corrected.")
    if transaction_type == "ADJUSTMENT" and (cash_delta is None or float_delta is None):
        raise ValidationError("Adjustments require explicit cash and float effects.")
    paid_by = str(paid_by or "").upper() if transaction_type in {"AIRTIME_SALE", "FLOAT_TOPUP", "CASH_REBALANCE", "PART_RETURN"} else ""
    if transaction_type == "PART_RETURN" and paid_by in PART_SOURCES:
        from apps.accounting.money_mode import part_names
        owed = owed_to_parts().get(paid_by.split(":")[0], Decimal("0"))
        name = part_names().get(paid_by.split(":")[0], paid_by.split(":")[0].title())
        if not owed:
            raise ValidationError(f"The agency owes {name} nothing: none of {name}'s money is in the agency.")
        if value > owed:
            raise ValidationError(f"The agency owes {name} {owed:,.2f}, less than {value:,.2f}. Return {owed:,.2f} or less.")
    if transaction_type == "CASH_REBALANCE" and not paid_by:
        paid_by = "OUTSIDE"  # recorded before the source was asked
    if paid_by in PART_SOURCES and transaction_type in {"FLOAT_TOPUP", "CASH_REBALANCE"}:
        available = _source_available(paid_by)
        if value + cost > available:
            label = next((row["label"] for row in agency_sources() if row["value"] == paid_by), paid_by)
            if is_employee(user):  # the other parts' money is the owner's to see
                raise ValidationError(f"{label} does not have that much. Choose another source, or ask the business owner.")
            raise ValidationError(f"{label} is only {available:,.2f}, less than {value + cost:,.2f}{' with the transaction cost' if cost else ''}. Choose another source, or record the money that came in first.")
    cash_effect, float_effect = deltas(transaction_type, value, cash_delta=cash_delta, float_delta=float_delta, privileged=privileged, paid_by=paid_by,
                                       return_from=str(return_from or "").upper(), already_in=already_in_float is True or str(already_in_float).lower() == "true")
    when = timezone.now() if occurred_at is None else occurred_at
    if when > timezone.now() or when < session.opened_at:
        raise ValidationError(f"The time must be during this shift: from {timezone.localtime(session.opened_at):%-d %b %Y %H:%M} up to now.")
    current_cash, current_float = session_balances(session)
    if transaction_type == "PART_RETURN" and (current_cash + cash_effect < 0 or current_float + float_effect < 0):
        side, has = ("cash", current_cash) if cash_effect else ("float", current_float)
        raise ValidationError(f"The agency's {side} is only {has:,.2f}, less than {value:,.2f}. Return less now, or return it from the "
                              f"{'float' if side == 'cash' else 'cash'}.")
    if cost and paid_by == "DRAWER" and current_cash + cash_effect - cost < 0:
        raise ValidationError(f"The agency's cash is only {current_cash:,.2f}, less than the {value:,.2f} top-up and its {cost:,.2f} transaction cost.")
    if current_cash + cash_effect < 0:
        raise ValidationError("Insufficient physical cash for this operation.")
    if current_float + float_effect < 0 or (transaction_type == "AIRTIME_SALE" and current_float < value):
        # Airtime always goes out of the float first, even when the customer pays back into it.
        raise ValidationError("Insufficient electronic float for this operation.")
    try:
        with transaction.atomic():
            entry = MpesaTransaction.objects.create(
                internal_reference=f"MPA-{timezone.now():%y%m%d}-{uuid4().hex[:8].upper()}",
                idempotency_key=idempotency_key,
                outlet=session.outlet,
                session=session,
                transaction_type=transaction_type,
                amount=value,
                cash_delta=cash_effect,
                float_delta=float_effect,
                provider_reference=provider_reference or None,
                customer_reference=customer_reference,
                customer_name=customer[0],
                customer_phone=customer[1],
                customer_id_number=customer[2],
                paid_by=paid_by,
                commission_balance=commission_balance,
                performed_by=user,
                occurred_at=when,
                notes=notes,
            )
    except IntegrityError as exc:
        duplicate = MpesaTransaction.objects.filter(idempotency_key=idempotency_key).first()
        if duplicate:
            return duplicate, False
        if provider_reference and MpesaTransaction.objects.filter(provider_reference=provider_reference).exists():
            raise ValidationError("That M-Pesa agency reference has already been posted.") from exc
        raise
    if paid_by in PART_SOURCES and transaction_type in {"FLOAT_TOPUP", "CASH_REBALANCE"}:
        # The part the money came from has that much less.
        from apps.accounting.services import post
        part, place = paid_by.split(":")
        post(unit=part, method=place, amount=-value, kind="TRANSFER", reference=f"To the M-Pesa agency ({entry.internal_reference})",
             key=f"agency-source:{entry.pk}", user=user, occurred_at=entry.occurred_at, branch=session.outlet.store)
    if transaction_type == "PART_RETURN":
        # The part the money goes back to has that much more, in the place it went into.
        from apps.accounting.services import post
        part, place = paid_by.split(":")
        post(unit=part, method=place, amount=value, kind="TRANSFER", reference=f"Returned from the M-Pesa agency ({entry.internal_reference})",
             key=f"agency-source:{entry.pk}", user=user, occurred_at=entry.occurred_at, branch=session.outlet.store)
    action = {"CUSTOMER_DEPOSIT": "MPESA_DEPOSIT_POSTED", "CUSTOMER_WITHDRAWAL": "MPESA_WITHDRAWAL_POSTED", "FLOAT_TOPUP": "MPESA_FLOAT_TOPUP", "ADJUSTMENT": "MPESA_ADJUSTMENT", "INVESTMENT": "MPESA_INVESTMENT_TRANSFER", "COMMISSION": "MPESA_COMMISSION_RECEIVED", "AIRTIME_SALE": "MPESA_AIRTIME_SOLD", "PART_RETURN": "MPESA_PART_RETURN", "EXPENSE": "MPESA_EXPENSE_PAID"}.get(transaction_type, "MPESA_REBALANCE")
    audit(action, entry, user, after={"amount": str(value), "cash": str(current_cash + cash_effect), "float": str(current_float + float_effect)})
    topup_cost.record(entry, cost, user)
    return entry, True


@transaction.atomic
def add_provider_reference(*, entry, reference, user):
    """The M-Pesa confirmation code for a transaction recorded before it was done on the line. Set once."""
    lock_business()
    entry = MpesaTransaction.objects.select_for_update().select_related("session").get(pk=entry.pk)
    reference = (reference or "").strip().upper()
    if not reference:
        raise ValidationError("Enter the M-Pesa confirmation code.")
    if entry.provider_reference:
        if entry.provider_reference == reference:
            return entry
        raise ValidationError("This transaction already has a confirmation code.")
    if not on_shift(user, entry.session):
        raise ValidationError("You can only update transactions from your own M-Pesa session.")
    if MpesaTransaction.objects.filter(provider_reference=reference).exists():
        raise ValidationError("That M-Pesa confirmation code is already recorded on another transaction.")
    entry.provider_reference = reference
    entry.save(update_fields=["provider_reference"])
    audit("MPESA_REFERENCE_ADDED", entry, user, after={"reference": reference})
    return entry


@transaction.atomic
def reverse_transaction(*, original, user, idempotency_key, reason, allow_investment=False, allow_commission=False, allow_expense=False, allow_cost=False):
    lock_business()
    if not reason.strip():
        raise ValidationError("A reversal reason is required.")
    original = MpesaTransaction.objects.select_for_update().select_related("session", "outlet").get(pk=original.pk)
    if hasattr(original, "reversal"):
        return original.reversal, False
    if original.transaction_type == "REVERSAL":
        raise ValidationError("A reversal cannot itself be reversed.")
    if original.transaction_type == "INVESTMENT" and not allow_investment:
        raise ValidationError("Money moved to or from an investment is corrected on the Investments page, so the investment stays right.")
    from apps.accounting.investments import TO_FLOAT
    if original.idempotency_key.startswith(TO_FLOAT) and not allow_investment:
        raise ValidationError("This float came out of an investment. Undo it on the Investments page, so the account stays right too.")
    if original.transaction_type == "EXPENSE" and not allow_expense:
        raise ValidationError("A cost paid from the agency is corrected on the Expenses page, by cancelling the expense.")
    from . import topup_cost
    if original.idempotency_key.startswith(topup_cost.BROUGHT_IN) and not allow_cost:
        raise ValidationError("This cash paid the transaction cost of a float top-up. Correct or reverse the top-up itself, and this follows it.")
    if original.transaction_type == "COMMISSION" and not allow_commission:
        raise ValidationError("Commission is corrected on the Commission page, so the agency's income stays right.")
    session = MpesaSession.objects.select_for_update().get(pk=original.session_id)
    if session.status != MpesaSession.OPEN:
        raise ValidationError("Reversals must be posted before the session closes.")
    # An employee cancels only what they recorded themselves, while the shift is open.
    if not (is_business_manager(user) or is_employee(user) and original.performed_by_id == user.id):
        raise ValidationError("Manager or Owner permission is required to reverse an M-Pesa agency transaction.")
    if original.transaction_type == "FLOAT_TOPUP":
        topup_cost.undo(original, user, reason)
    current_cash, current_float = session_balances(session)
    if current_cash - original.cash_delta < 0 or current_float - original.float_delta < 0:
        raise ValidationError("The reversal would create a negative operational balance.")
    if original.transaction_type in BORROWED and original.paid_by in PART_SOURCES:
        # Part of it may already be paid back: undoing all of it would leave the agency owed money by that part.
        part = original.paid_by.split(":")[0]
        if owed_to_parts().get(part, Decimal("0")) < original.amount:
            raise ValidationError("Some of this money was already returned. Undo the return first, then this.")
    reversal = MpesaTransaction.objects.create(
        internal_reference=f"MPR-{timezone.now():%y%m%d}-{uuid4().hex[:8].upper()}", idempotency_key=idempotency_key,
        outlet=original.outlet, session=session, transaction_type="REVERSAL", amount=original.amount,
        cash_delta=-original.cash_delta, float_delta=-original.float_delta, reversal_of=original,
        performed_by=user, occurred_at=timezone.now(), notes=reason,
    )
    # Money that came from another part goes back to it.
    from apps.accounting.models import CashEntry
    source = CashEntry.objects.filter(source_key=f"agency-source:{original.pk}", reversal__isnull=True).first()
    if source:
        from apps.accounting.services import reverse
        reverse(entry=source, user=user, reason=f"Reversed on the M-Pesa desk: {reason}", allow_transfer=True)
    audit("MPESA_TRANSACTION_REVERSED", reversal, user, after={"original": original.provider_reference or original.internal_reference, "reason": reason,
                                                             "type": original.transaction_type, "amount": str(original.amount)})
    return reversal, True


@transaction.atomic
def correct_transaction(*, original, user, key, reason, amount, customer_phone=None, customer_id_number=None, provider_reference=None, paid_by=None,
                        commission_balance=None, transaction_cost=None):
    """Fixes a mistake in a recorded transaction (amount, customer details, transaction ID) in one step: the wrong
    entry is reversed and the right one recorded, linked to it. Nothing is overwritten, so cash, float, the books and
    the monthly report all show what happened and why. Managers and owners, while the shift is open."""
    lock_business()
    if not str(reason or "").strip():
        raise ValidationError("Say what was wrong, so the correction explains itself.")
    existing = MpesaTransaction.objects.filter(idempotency_key=f"{key}-corrected").first()
    if existing:
        return existing
    original = MpesaTransaction.objects.select_for_update().select_related("session").get(pk=original.pk)
    if original.transaction_type in {"REVERSAL", "ADJUSTMENT", "INVESTMENT", "COMMISSION", "PART_RETURN", "EXPENSE"}:
        raise ValidationError("Only deposits, withdrawals, airtime sales, float top-ups and cash rebalances can be corrected. Undo a return and record it again.")
    if hasattr(original, "reversal"):
        raise ValidationError("This transaction was already reversed or corrected.")
    code = (original.provider_reference if provider_reference is None else str(provider_reference or "").strip().upper()) or None
    phone = original.customer_phone if customer_phone is None else customer_phone
    id_number = original.customer_id_number if customer_id_number is None else customer_id_number
    from . import topup_cost
    cost = topup_cost.costs([original.pk]).get(original.pk) if transaction_cost is None else transaction_cost
    reverse_transaction(original=original, user=user, idempotency_key=f"{key}-reversal", reason=f"Corrected: {reason.strip()}")
    if code and code == original.provider_reference:
        # The transaction ID belongs to the corrected entry now; the reversed one keeps it in its notes and the audit log.
        MpesaTransaction.objects.filter(pk=original.pk).update(provider_reference=None,
                                                                notes=(original.notes + f" [Transaction ID {code} moved to its correction]").strip())
    corrected, _ = post_transaction(session=original.session, transaction_type=original.transaction_type, transaction_amount=amount, user=user,
                                    idempotency_key=f"{key}-corrected", provider_reference=code, customer_name=original.customer_name,
                                    customer_phone=phone, customer_id_number=id_number, paid_by=paid_by or original.paid_by or ("DRAWER" if original.transaction_type == "FLOAT_TOPUP" else "OUTSIDE" if original.transaction_type == "CASH_REBALANCE" else ""),
                                    commission_balance=original.commission_balance if commission_balance is None else commission_balance,
                                    transaction_cost=cost, notes=f"Correction of {original.internal_reference}: {reason.strip()}")
    MpesaTransaction.objects.filter(pk=corrected.pk).update(corrects=original)
    corrected.refresh_from_db()
    audit("MPESA_TRANSACTION_CORRECTED", corrected, user, before={"reference": original.internal_reference, "amount": str(original.amount),
          "phone": original.customer_phone, "id_number": original.customer_id_number, "code": original.provider_reference or ""},
          after={"amount": str(corrected.amount), "phone": corrected.customer_phone, "id_number": corrected.customer_id_number,
                 "code": corrected.provider_reference or "", "reason": reason.strip()})
    return corrected


@transaction.atomic
def reconcile_session(*, session, user, actual_cash, actual_float, reason="", notes="", cash_count=None, commission_balance=None):
    session = MpesaSession.objects.select_for_update().get(pk=session.pk)
    if session.status != MpesaSession.OPEN:
        raise ValidationError("This M-Pesa session is already closed.")
    if not on_shift(user, session):
        raise ValidationError("You can only reconcile your assigned M-Pesa session.")
    expected_cash, expected_float = session_balances(session)
    actual_cash, count = counted_cash(actual_cash, cash_count)
    actual_float = Decimal(str(actual_float))
    if actual_cash < 0 or actual_float < 0:
        raise ValidationError("Actual cash and float cannot be negative.")
    # The shift closes with its commission balance too, read off the agent line, next to what the app expected it to be.
    # An employee reads it blind, like the cash: they never see what was expected, and the owner sees any difference.
    reading = parse_reading(commission_balance)
    expected_commission = commission_variance = None
    if reading is not None:
        from .commission_learning import balance_now
        expected_commission = balance_now(session.outlet_id)["value"]
        commission_variance = None if expected_commission is None else reading - expected_commission
    cash_variance, float_variance = actual_cash - expected_cash, actual_float - expected_float
    if (cash_variance or float_variance) and not reason.strip() and is_employee(user):
        # A blind count: the employee never sees what was expected, so the owner sees the difference and follows it up.
        reason = f"Counted by {user.get_full_name() or user.username}: differs from what was expected, for the owner to check."
    if (cash_variance or float_variance) and not reason.strip():
        raise ValidationError("A reason is required when reconciliation has a variance.")
    reconciliation = MpesaReconciliation.objects.create(
        session=session, expected_cash=expected_cash, actual_cash=actual_cash, cash_variance=cash_variance,
        expected_float=expected_float, actual_float=actual_float, float_variance=float_variance,
        reason=reason, operator=user, reviewed_by=user if is_business_manager(user) else None, notes=notes, cash_count=count,
    )
    if reading is not None:
        session.closing_commission_expected = expected_commission
        session.closing_commission_balance = reading
    session.status = MpesaSession.CLOSED
    session.closing_cash_actual = actual_cash
    session.closing_float_actual = actual_float
    session.closed_at = timezone.now()
    session.closed_by = user
    session.save(update_fields=["status", "closing_cash_actual", "closing_float_actual", "closed_at", "closed_by", "updated_at",
                                "closing_commission_balance", "closing_commission_expected"])
    audit("MPESA_RECONCILIATION", reconciliation, user, after={"cash_variance": str(cash_variance), "float_variance": str(float_variance),
                                                               "commission_balance": None if reading is None else str(reading),
                                                               "commission_variance": None if commission_variance is None else str(commission_variance)})
    return reconciliation


def record_commission(*, outlet, user, period, commission_amount, reference, settlement_method, recognized_at=None, notes="", key=None, session_id=None):
    """Safaricom's commission for a month; see commission.py for how it is counted."""
    from .commission import record
    return record(outlet=outlet, user=user, period=period, amount=commission_amount, reference=reference, settlement=settlement_method,
                  key=key, paid_on=recognized_at, notes=notes, session_id=session_id)
