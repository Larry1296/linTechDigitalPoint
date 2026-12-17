"""Daily shifts, 6 am to 11 pm, and money checks.

A shift runs one day: it is opened from 6 am with the cash and float counted, and closed by 11 pm with them counted
again, so every day's money is checked against that day's records. After 11 pm nothing more is recorded on it until
it is closed; the next day's shift is opened from 6 am. The owner can also check the money at any time in between.
(From 28 Nov to 1 Dec 2026 shifts ran the working week with two surprise checks; those records stay as they were.)

The figure that must agree is the total money in operation, cash plus float: deposits and withdrawals only swap one for
the other. A split that differs while the total agrees is shown too, since it usually means a deposit or withdrawal was
not recorded or was recorded the wrong way round.
"""
from datetime import datetime, time
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.tenancy.permissions import is_business_manager, is_employee

from .models import MpesaMoneyCheck, MpesaSession

OPENS, CLOSES = 6, 23  # the shift's day: from 6 am to 11 pm, local time


def hours():
    """(opening hour, closing hour), or None when the day has no hours (tests that do not test them)."""
    return getattr(settings, "MPESA_SHIFT_HOURS", (OPENS, CLOSES))


def _hour(hour):
    return f"{hour % 12 or 12} {'am' if hour < 12 else 'pm'}"


def shift_day(session):
    """The day the shift is for: the day it opened. A weekly shift still open when daily shifts came back is due to
    close like any other, at 11 pm on the day it opened."""
    return timezone.localdate(session.opened_at)


def ends_at(session):
    """When the shift's day ends (11 pm on its day), or None without shift hours."""
    if not hours():
        return None
    return timezone.make_aware(datetime.combine(shift_day(session), time(hours()[1])), timezone.get_current_timezone())


def check_opening(now=None):
    """A shift is opened only within the day's hours: from 6 am, and not at or after 11 pm."""
    if not hours():
        return
    local = timezone.localtime(now or timezone.now())
    opens, closes = hours()
    if not opens <= local.hour < closes:
        raise ValidationError(f"Shifts run from {_hour(opens)} to {_hour(closes)}. Open today's shift from {_hour(opens)}.")


def check_recording(session, now=None):
    """Nothing is recorded on a shift after its day ended: it is closed with the count first, then today's is opened."""
    end = ends_at(session)
    if end and (now or timezone.now()) >= end:
        day = shift_day(session)
        raise ValidationError(f"This shift ended at {_hour(hours()[1])} on {day:%a %d %b}. Count the cash and float and close it, "
                              "then open today's shift to carry on.")


def overdue(session, now=None):
    """True when an open shift's day has ended and it still needs closing."""
    end = ends_at(session)
    return bool(session and session.status == MpesaSession.OPEN and end and (now or timezone.now()) >= end)


def schedule(session):
    """Set the shift's day. Called when the shift opens."""
    session.runs_until = timezone.localdate(session.opened_at)
    session.save(update_fields=["runs_until", "updated_at"])


def due_check(session, now=None):
    """No surprise check is ever due: every shift is counted at its close each day. (Kept for the weekly shifts' records.)"""
    return None


def checks_left(session):
    return 0


def check_row(check, *, money=True):
    """A counted check as the page shows it; ``money`` False leaves out every figure (an employee's view)."""
    row = {"id": check.pk, "due_at": check.due_at, "counted_at": check.counted_at, "surprise": check.due_at is not None,
           "counted_by": (check.counted_by.get_full_name() or check.counted_by.username) if check.counted_by_id else ""}
    if money and check.counted_at:
        split = (check.cash - check.expected_cash) if check.difference == 0 else Decimal("0")
        row.update({"cash": check.cash, "float": check.float, "total": check.cash + check.float, "expected_cash": check.expected_cash,
                    "expected_float": check.expected_float, "expected_total": check.expected_cash + check.expected_float,
                    "difference": check.difference, "split_off": split, "reason": check.reason})
    return row


@transaction.atomic
def count(*, session, user, actual_cash, actual_float, cash_count=None, reason="", check_id=None):
    """Record a money check on the open shift: the surprise check that is due, or the owner's own check at any time.

    An employee counts blind, as at the close: they never see what was expected, and a difference is recorded for the
    owner to follow up. The owner gives a reason when the total differs."""
    from .services import audit, counted_cash, on_shift, session_balances
    session = MpesaSession.objects.select_for_update().get(pk=session.pk)
    if session.status != MpesaSession.OPEN:
        raise ValidationError("The shift is closed: its money was counted at the close.")
    if not on_shift(user, session):
        raise ValidationError("You can only check the money on your own shift.")
    check = due_check(session) if check_id in (None, "") else session.money_checks.filter(pk=check_id).first()
    if check_id not in (None, "") and (check is None or check.counted_at or (check.due_at and check.due_at > timezone.now())):
        raise ValidationError("That money check is not waiting to be counted.")
    if check is None:
        if not is_business_manager(user):
            raise ValidationError("Only the business owner checks the money in the middle of the day; you count it when you close the shift.")
        check = MpesaMoneyCheck(session=session)  # the owner's own check
    cash, normalised = counted_cash(actual_cash, cash_count)
    try:
        electronic_float = Decimal(str(actual_float).replace(",", "").strip()).quantize(Decimal("0.01"))
    except Exception:
        raise ValidationError("Enter the float on the M-Pesa line as an amount.")
    if cash < 0 or electronic_float < 0:
        raise ValidationError("The cash and float cannot be negative.")
    expected_cash, expected_float = session_balances(session)
    difference = (cash + electronic_float) - (expected_cash + expected_float)
    reason = str(reason or "").strip()
    if difference and not reason:
        if is_employee(user):
            reason = f"Counted by {user.get_full_name() or user.username}: the total differs from the records, for the owner to check."
        else:
            raise ValidationError(f"The money counted is {difference:+,.2f} against the records. Say why, for example a transaction not recorded yet.")
    check.counted_at, check.counted_by, check.cash, check.float = timezone.now(), user, cash, electronic_float
    check.expected_cash, check.expected_float, check.cash_count, check.reason = expected_cash, expected_float, normalised, reason
    check.save()
    audit("MPESA_MONEY_CHECK", check, user, after={"difference": f"{difference:.2f}", "cash_variance": f"{cash - expected_cash:.2f}",
                                                    "float_variance": f"{electronic_float - expected_float:.2f}", "surprise": check.due_at is not None,
                                                    "reason": reason})
    if normalised:
        from .models import MpesaNoteCount
        # The drawer was just counted note by note: the running count carries on from it (notes.py).
        MpesaNoteCount.objects.create(session=session, full=True, notes=normalised, total=cash, expected=expected_cash, counted_by=user)
    return check
