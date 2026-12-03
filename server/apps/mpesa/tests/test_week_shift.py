"""Daily M-Pesa shifts, 6 am to 11 pm: opened from 6 am, nothing recorded after 11 pm until closed; the owner can
check the money at any time in between."""
from datetime import date, datetime
from decimal import Decimal
from unittest import mock

import pytest
from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.core.models import AuditLog, Store
from apps.mpesa.models import MpesaOutlet
from apps.mpesa.services import open_session, post_transaction, reconcile_session
from apps.mpesa.week_shift import count, due_check, ends_at, overdue

TUESDAY = date(2026, 12, 1)


def at(day, hour=8, minute=0):
    return timezone.make_aware(datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=minute))


@pytest.fixture
def day(db, settings):
    settings.MPESA_SHIFT_HOURS = (6, 23)
    owner = User.objects.create_superuser("agency-owner", "owner@example.test", "test")
    outlet = MpesaOutlet.objects.create(store=Store.objects.create(name="LinTech"), display_name="Main M-Pesa")
    with mock.patch("django.utils.timezone.now", return_value=at(TUESDAY)):
        session = open_session(outlet=outlet, operator=owner, opening_cash="20000", opening_float="30000")
    return owner, outlet, session


@pytest.mark.django_db
def test_a_shift_is_the_days_and_ends_at_11_pm_with_no_surprise_checks(day):
    _, _, session = day
    assert session.runs_until == TUESDAY and ends_at(session) == at(TUESDAY, 23)
    assert session.money_checks.count() == 0
    with mock.patch("django.utils.timezone.now", return_value=at(TUESDAY, 22, 59)):
        assert due_check(session) is None and not overdue(session)
    with mock.patch("django.utils.timezone.now", return_value=at(TUESDAY, 23)):
        assert overdue(session)


@pytest.mark.django_db
def test_nothing_is_recorded_after_11_pm_until_the_shift_is_closed_and_the_next_opens_from_6_am(day):
    owner, outlet, session = day
    with mock.patch("django.utils.timezone.now", return_value=at(TUESDAY, 22, 50)):
        post_transaction(session=session, transaction_type="CUSTOMER_DEPOSIT", transaction_amount="5000", user=owner, idempotency_key="d-1")
    with mock.patch("django.utils.timezone.now", return_value=at(TUESDAY, 23, 5)):
        with pytest.raises(ValidationError, match="ended at 11 pm on Tue 01 Dec"):
            post_transaction(session=session, transaction_type="CUSTOMER_DEPOSIT", transaction_amount="100", user=owner, idempotency_key="d-2")
        reconcile_session(session=session, user=owner, actual_cash="25000", actual_float="25000")  # closing is always allowed
    wednesday = date(2026, 12, 2)
    for too_early_or_late in (at(wednesday, 5, 59), at(wednesday, 23, 0)):
        with mock.patch("django.utils.timezone.now", return_value=too_early_or_late):
            with pytest.raises(ValidationError, match="Shifts run from 6 am to 11 pm"):
                open_session(outlet=outlet, operator=owner, opening_cash="25000", opening_float="25000")
    with mock.patch("django.utils.timezone.now", return_value=at(wednesday, 6)):
        assert open_session(outlet=outlet, operator=owner, opening_cash="25000", opening_float="25000").runs_until == wednesday


@pytest.mark.django_db
def test_yesterdays_shift_left_open_must_be_closed_before_recording(day):
    owner, _, session = day
    with mock.patch("django.utils.timezone.now", return_value=at(date(2026, 12, 2), 9)):
        assert overdue(session)
        with pytest.raises(ValidationError, match="close it, then open today's shift"):
            post_transaction(session=session, transaction_type="CUSTOMER_WITHDRAWAL", transaction_amount="100", user=owner, idempotency_key="w-1")


@pytest.mark.django_db
def test_the_owner_checks_the_money_any_time_and_a_difference_needs_a_reason(day):
    # Midday on the shift's own day: the shift is still open (run on a later day it would have ended at 11 pm).
    with mock.patch("django.utils.timezone.now", return_value=at(TUESDAY, 12)):
        owner, _, session = day
        post_transaction(session=session, transaction_type="CUSTOMER_DEPOSIT", transaction_amount="5000", user=owner, idempotency_key="d-1")
        with pytest.raises(ValidationError, match="-500.00 against the records"):
            count(session=session, user=owner, actual_cash="25000", actual_float="24500")
        checked = count(session=session, user=owner, actual_cash="25000", actual_float="24500", reason="Float sent to the shop till")
        assert checked.due_at is None and checked.difference == Decimal("-500") and checked.expected_float == Decimal("25000")
        assert AuditLog.objects.get(action="MPESA_MONEY_CHECK").after["difference"] == "-500.00"
        # A 1,000 deposit not recorded: the total agrees, the split does not.
        from apps.mpesa.week_shift import check_row
        row = check_row(count(session=session, user=owner, actual_cash="26000", actual_float="24000"))
        assert row["difference"] == 0 and row["split_off"] == Decimal("1000")


@pytest.mark.django_db
def test_an_employee_counts_at_the_close_not_in_the_middle_of_the_day(day):
    _, _, session = day
    from apps.tenancy.models import Membership, Organization
    worker = User.objects.create_user("desk-worker", first_name="Jane")
    Membership.objects.update_or_create(user=worker, organization=Organization.objects.get(), defaults={"role": "EMPLOYEE", "status": "ACTIVE", "open_pages": ["mpesa"]})
    with pytest.raises(ValidationError, match="count it when you close the shift"):
        count(session=session, user=worker, actual_cash="20000", actual_float="30000")
