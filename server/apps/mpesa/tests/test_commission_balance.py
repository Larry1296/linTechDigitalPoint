"""The commission balance read off the agent line after each deposit, withdrawal or airtime sale, kept with the transaction."""
from decimal import Decimal

import pytest
from django.contrib.auth.models import User
from rest_framework.exceptions import ValidationError

from apps.core.models import Store
from apps.mpesa.models import MpesaOutlet
from apps.mpesa.services import correct_transaction, open_session, post_transaction

pytestmark = pytest.mark.django_db


@pytest.fixture
def shift(db):
    operator = User.objects.create_superuser("commission-operator", "commission@example.test", "test")
    outlet = MpesaOutlet.objects.create(store=Store.objects.create(name="LinTech"), display_name="Main M-Pesa")
    return operator, open_session(outlet=outlet, operator=operator, opening_cash="50000", opening_float="50000")


def post(shift, transaction_type, key, **extra):
    operator, session = shift
    return post_transaction(session=session, transaction_type=transaction_type, transaction_amount="500", user=operator, idempotency_key=key, **extra)[0]


def test_the_balance_is_kept_with_deposits_withdrawals_and_airtime(shift):
    assert post(shift, "CUSTOMER_DEPOSIT", "d1", commission_balance="1,250.50").commission_balance == Decimal("1250.50")
    assert post(shift, "CUSTOMER_WITHDRAWAL", "w1", commission_balance="1268").commission_balance == Decimal("1268.00")
    assert post(shift, "AIRTIME_SALE", "a1", paid_by="CASH", commission_balance="1270").commission_balance == Decimal("1270.00")


def test_the_balance_is_optional_and_never_negative(shift):
    assert post(shift, "CUSTOMER_DEPOSIT", "d2").commission_balance is None
    assert post(shift, "CUSTOMER_DEPOSIT", "d3", commission_balance="").commission_balance is None
    with pytest.raises(ValidationError, match="below zero"):
        post(shift, "CUSTOMER_DEPOSIT", "d4", commission_balance="-5")
    with pytest.raises(ValidationError, match="as a number"):
        post(shift, "CUSTOMER_WITHDRAWAL", "w2", commission_balance="abc")


def test_a_correction_keeps_the_balance_unless_a_new_one_is_given(shift):
    operator, _ = shift
    first = post(shift, "CUSTOMER_WITHDRAWAL", "w3", commission_balance="900")
    kept = correct_transaction(original=first, user=operator, key="c1", reason="typed 500, was 600", amount="600")
    assert kept.commission_balance == Decimal("900.00")
    fixed = correct_transaction(original=kept, user=operator, key="c2", reason="balance misread", amount="600", commission_balance="912")
    assert fixed.commission_balance == Decimal("912.00")


def learned(session):
    from apps.mpesa.commission_learning import earned, learn
    return earned(*learn([session.outlet_id]))


def record(shift, transaction_type, amount, key, reading=None, **extra):
    operator, session = shift
    return post_transaction(session=session, transaction_type=transaction_type, transaction_amount=amount, user=operator, idempotency_key=key,
                            commission_balance=reading, **extra)[0]


def test_the_rise_between_readings_is_what_each_transaction_earned(shift):
    _, session = shift
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "m1", "100")
    second = record(shift, "CUSTOMER_WITHDRAWAL", "1500", "m2", "118")
    third = record(shift, "CUSTOMER_DEPOSIT", "700", "m3", "118")  # a deposit can earn nothing
    results = learned(session)
    assert results[second.pk] == (Decimal("18.00"), "measured")
    assert results[third.pk] == (Decimal("0.00"), "measured")


def test_the_app_fills_in_commission_it_has_learned_and_leaves_the_rest_unknown(shift):
    _, session = shift
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "l1", "100")
    record(shift, "CUSTOMER_WITHDRAWAL", "1200", "l2", "118")
    record(shift, "CUSTOMER_WITHDRAWAL", "2000", "l3", "136")  # 1,200 and 2,000 both earned 18: one band
    between = record(shift, "CUSTOMER_WITHDRAWAL", "1500", "l4")  # no reading: lies inside the learned band
    same = record(shift, "CUSTOMER_WITHDRAWAL", "2000", "l5")  # no reading: an amount already measured
    unseen = record(shift, "CUSTOMER_WITHDRAWAL", "9000", "l6")  # beyond anything seen
    deposit = record(shift, "CUSTOMER_DEPOSIT", "1500", "l7")  # withdrawals teach nothing about deposits
    results = learned(session)
    assert results[between.pk] == (Decimal("18.00"), "learned")
    assert results[same.pk] == (Decimal("18.00"), "learned")
    assert results[unseen.pk] == (None, None)
    assert results[deposit.pk] == (None, None)
    from apps.mpesa.commission_learning import for_shift
    assert for_shift(session) == {"earned": Decimal("72.00"), "measured": 2, "learned": 2, "unknown": 3}


def test_an_unread_transaction_or_a_payout_in_between_measures_nothing(shift):
    _, session = shift
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "u1", "100")
    record(shift, "CUSTOMER_DEPOSIT", "5000", "u2")  # not read: the next rise is two transactions' commission
    after_gap = record(shift, "CUSTOMER_WITHDRAWAL", "1000", "u3", "150")
    after_payout = record(shift, "CUSTOMER_WITHDRAWAL", "1000", "u4", "10")  # Safaricom paid the balance out
    results = learned(session)
    assert results[after_gap.pk] == (None, None)
    assert results[after_payout.pk] == (None, None)


def test_the_reading_a_shift_opens_with_measures_its_first_transaction(db):
    from apps.mpesa.api import money_in_operation
    from apps.mpesa.services import reconcile_session
    operator = User.objects.create_superuser("opening-reader", "opening@example.test", "test")
    outlet = MpesaOutlet.objects.create(store=Store.objects.create(name="Opening shop"), display_name="Till")
    first = open_session(outlet=outlet, operator=operator, opening_cash="5000", opening_float="5000", commission_balance="1,200")
    assert first.opening_commission_balance == Decimal("1200.00")
    assert money_in_operation(outlet)["commission_balance"] == Decimal("1200.00")
    shift = (operator, first)
    earned_first = record(shift, "CUSTOMER_WITHDRAWAL", "1000", "o1", "1212")
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "o2")  # unread: the closing reading is still 1,212
    assert money_in_operation(outlet)["commission_balance"] == Decimal("1212.00")
    reconcile_session(session=first, user=operator, actual_cash="3000", actual_float="7000")
    second = open_session(outlet=outlet, operator=operator, opening_cash="3000", opening_float="7000", commission_balance="0")  # paid out
    after_payout = record((operator, second), "CUSTOMER_WITHDRAWAL", "1500", "o3", "18")
    results = learned(second)
    assert results[earned_first.pk] == (Decimal("12.00"), "measured")
    assert results[after_payout.pk] == (Decimal("18.00"), "measured")
    from apps.mpesa.commission_learning import for_shift
    assert for_shift(second) == {"earned": Decimal("18.00"), "measured": 1, "learned": 0, "unknown": 0}  # the opening is not a transaction
    reconcile_session(session=second, user=operator, actual_cash="4500", actual_float="5500", reason="closing for the next check")  # one shift open at a time
    other = MpesaOutlet.objects.create(store=outlet.store, display_name="Second till")
    with pytest.raises(ValidationError, match="below zero"):
        open_session(outlet=other, operator=operator, opening_cash="0", opening_float="0", commission_balance="-1")


def test_a_reading_taken_during_an_open_shift_measures_the_next_transaction(shift):
    from apps.mpesa.api import money_in_operation
    from apps.mpesa.services import reconcile_session, record_commission_balance
    operator, session = shift  # opened before the app asked for a reading
    unread = record(shift, "CUSTOMER_WITHDRAWAL", "1000", "r1")
    assert money_in_operation(session.outlet)["commission_balance"] is None
    assert money_in_operation(session.outlet)["open_session"] == session.pk
    record_commission_balance(session=session, user=operator, value="2,400")
    assert money_in_operation(session.outlet)["commission_balance"] == Decimal("2400.00")
    after = record(shift, "CUSTOMER_WITHDRAWAL", "1500", "r2", "2418")
    results = learned(session)
    assert results[unread.pk] == (None, None)
    assert results[after.pk] == (Decimal("18.00"), "measured")
    with pytest.raises(ValidationError, match="Enter the commission balance"):
        record_commission_balance(session=session, user=operator, value="")
    reconcile_session(session=session, user=operator, actual_cash="47500", actual_float="52500")
    assert money_in_operation(session.outlet)["commission_balance"] == Decimal("2418.00")
    with pytest.raises(ValidationError, match="closed"):
        record_commission_balance(session=session, user=operator, value="2500")


def test_the_balance_now_adds_what_the_app_worked_out_since_the_last_reading(shift):
    from apps.mpesa.api import money_in_operation
    _, session = shift
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "b1", "100")
    record(shift, "CUSTOMER_WITHDRAWAL", "1200", "b2", "118")
    record(shift, "CUSTOMER_WITHDRAWAL", "2000", "b3", "136")  # 1,200 to 2,000 earn 18
    record(shift, "CUSTOMER_WITHDRAWAL", "1500", "b4")  # no reading: worked out as 18
    record(shift, "CUSTOMER_WITHDRAWAL", "2000", "b5")  # no reading: worked out as 18
    record(shift, "CUSTOMER_WITHDRAWAL", "9000", "b6")  # not known yet: adds nothing
    money = money_in_operation(session.outlet)
    assert money["commission_balance"] == Decimal("172.00")
    assert (money["commission_read"], money["commission_worked_out"], money["commission_unknown"]) == (Decimal("136.00"), Decimal("36.00"), 1)
    record(shift, "CUSTOMER_WITHDRAWAL", "1500", "b7", "250")  # a new reading starts again from it
    money = money_in_operation(session.outlet)
    assert (money["commission_balance"], money["commission_worked_out"], money["commission_unknown"]) == (Decimal("250.00"), Decimal("0"), 0)


def test_a_correction_stands_where_the_wrong_entry_was(shift):
    operator, session = shift
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "c3", "100")
    wrong = record(shift, "CUSTOMER_WITHDRAWAL", "700", "c4", "118")
    later = record(shift, "CUSTOMER_WITHDRAWAL", "1500", "c5", "136")
    fixed = correct_transaction(original=wrong, user=operator, key="c6", reason="typed 700, was 1,300", amount="1300")
    results = learned(session)
    assert results[fixed.pk] == (Decimal("18.00"), "measured")
    assert results[later.pk] == (Decimal("18.00"), "measured")
    assert wrong.pk not in results


def test_a_reading_counts_when_the_unread_transactions_before_it_are_already_known(shift):
    _, session = shift
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "g1", "100")
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "g2", "112")
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "g2b", "124")  # 1,000 earns 12, twice: confirmed
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "g3")  # not read, but known: 12
    new = record(shift, "CUSTOMER_WITHDRAWAL", "3000", "g4", "166")  # 166 - 124 - 12 = 30
    assert learned(session)[new.pk] == (Decimal("30.00"), "measured")


def test_the_form_asks_a_few_times_then_the_box_goes_away(shift):
    from apps.mpesa.commission_learning import advice
    _, session = shift
    outlet = session.outlet_id
    assert asked(outlet, "CUSTOMER_WITHDRAWAL", "1000") == (None, True, "new")
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "q1", "100")
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "q2", "112")  # one measurement: not trusted yet
    assert advice(outlet, "CUSTOMER_WITHDRAWAL", Decimal("1000"))["ask"] is True
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "q3", "124")  # the same again: learned
    assert asked(outlet, "CUSTOMER_WITHDRAWAL", "1000") == (Decimal("12.00"), False, None)
    assert advice(outlet, "CUSTOMER_DEPOSIT", Decimal("1000"))["ask"] is True  # deposits not learned yet
    for n in range(7):
        record(shift, "CUSTOMER_WITHDRAWAL", "1000", f"q-{n}")
    assert advice(outlet, "CUSTOMER_WITHDRAWAL", Decimal("1000"))["ask"] is False  # a learned amount: only a spot check now and then


def test_one_misread_balance_does_not_become_a_rate(shift):
    _, session = shift
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "x1", "100")
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "x2", "112")
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "x3", "124")
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "x4", "160")  # misread: 36
    unread = record(shift, "CUSTOMER_WITHDRAWAL", "1000", "x5")
    assert learned(session)[unread.pk] == (None, None)  # 12 then 36: not trusted until two agree again


def test_a_new_rate_leaves_earlier_transactions_at_the_old_rate(shift):
    _, session = shift
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "r1", "100")
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "r2", "112")
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "r3", "124")  # 12, twice: the rate
    before = record(shift, "CUSTOMER_WITHDRAWAL", "1000", "r4")  # not read: 12
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "r5", "151")  # 151 - 124 - 12 = 15: Safaricom changed it?
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "r6", "166")  # 15 again: the new rate, from the 151 reading
    after = record(shift, "CUSTOMER_WITHDRAWAL", "1000", "r7")
    found = learned(session)
    assert found[before.pk] == (Decimal("12.00"), "learned")  # what was earned before the change stays as it was
    assert found[after.pk] == (Decimal("15.00"), "learned")


def asked(outlet, kind, amount):
    from apps.mpesa.commission_learning import advice
    found = advice(outlet, kind, Decimal(amount))
    return found["earned"], found["ask"], found["reason"]


def learn_1000(shift, key, back=None):
    """1,000 withdrawals earn 12, read three times; ``back`` days ago if given."""
    from datetime import timedelta
    from django.core.cache import cache
    from django.utils import timezone
    from apps.mpesa.models import MpesaTransaction
    _, session = shift
    rows = [record(shift, "CUSTOMER_WITHDRAWAL", "1000", f"{key}{n}", reading) for n, reading in enumerate(("100", "112", "124"))]
    rows.append(record(shift, "CUSTOMER_WITHDRAWAL", "3000", f"{key}-high", "136"))  # 3,000 earns 12 too: one band
    if back:
        start = timezone.now() - timedelta(days=back)
        for n, row in enumerate(rows):
            MpesaTransaction.objects.filter(pk=row.pk).update(occurred_at=start + timedelta(minutes=n))
        cache.clear()
    return rows


def test_a_year_on_the_rates_are_checked_and_five_matching_readings_end_it(shift):
    from apps.mpesa.commission_learning import advice
    _, session = shift
    outlet = session.outlet_id
    learn_1000(shift, "y", back=400)
    assert advice(outlet, "CUSTOMER_WITHDRAWAL", Decimal("2000")) == {"earned": Decimal("12.00"), "ask": True, "reason": "yearly", "matched": 0, "needed": 5}
    for n in range(4):
        record(shift, "CUSTOMER_WITHDRAWAL", "1000", f"y-check{n}", str(148 + 12 * n))  # 12 each: the same as before
        assert asked(outlet, "CUSTOMER_WITHDRAWAL", "2000") == (Decimal("12.00"), True, "yearly")
    assert advice(outlet, "CUSTOMER_WITHDRAWAL", Decimal("2000"))["matched"] == 4
    record(shift, "CUSTOMER_WITHDRAWAL", "3000", "y-check5", "196")  # the fifth: Safaricom has not changed its rates
    assert asked(outlet, "CUSTOMER_WITHDRAWAL", "2000") == (Decimal("12.00"), False, None)


def test_a_year_on_a_new_rate_is_learned_and_last_year_keeps_the_old_one(shift):
    from apps.mpesa.commission_learning import advice
    _, session = shift
    outlet = session.outlet_id
    old = learn_1000(shift, "n", back=400)
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "n-check1", "163")  # 163 - 136 = 27: Safaricom raised it?
    assert asked(outlet, "CUSTOMER_WITHDRAWAL", "1000") == (None, True, "new")  # read once: asked again
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "n-check2", "190")  # 27 again: the new rate, matching from now
    assert advice(outlet, "CUSTOMER_WITHDRAWAL", Decimal("1000")) == {"earned": Decimal("27.00"), "ask": True, "reason": "yearly", "matched": 1, "needed": 5}
    for n in range(4):
        record(shift, "CUSTOMER_WITHDRAWAL", "1000", f"n-more{n}", str(217 + 27 * n))
    assert asked(outlet, "CUSTOMER_WITHDRAWAL", "1000") == (Decimal("27.00"), False, None)
    found = learned(session)
    assert found[old[2].pk] == (Decimal("12.00"), "measured")  # last year's figures stay as they were


def test_a_learned_table_is_spot_checked_now_and_then(shift):
    _, session = shift
    outlet = session.outlet_id
    learn_1000(shift, "s")
    reasons = []
    for n in range(21):
        reasons.append(asked(outlet, "CUSTOMER_WITHDRAWAL", "1000")[2])
        record(shift, "CUSTOMER_WITHDRAWAL", "1000", f"s-{n}")
    assert reasons[0] is None and "spot" in reasons
    assert 8 <= reasons.index("spot") <= 20  # at random, once every 8 to 20 transactions


def test_two_spot_checks_in_a_row_that_do_not_match_start_learning_again(shift):
    from apps.mpesa.commission_shared import tariff
    _, session = shift
    outlet = session.outlet_id
    learn_1000(shift, "c")
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "c-spot1", "151")  # 15, not 12
    assert tariff()["mode"] == "learned"  # one could be a misread
    record(shift, "CUSTOMER_WITHDRAWAL", "3000", "c-spot2", "166")  # 15 again, at another amount: rates changed
    assert tariff()["mode"] == "checking" and tariff()["reason"] == "changed"
    assert asked(outlet, "CUSTOMER_WITHDRAWAL", "2000")[1:] == (True, "changed")


def test_one_spot_check_that_does_not_match_then_one_that_does_is_a_misread(shift):
    from apps.mpesa.commission_shared import tariff
    learn_1000(shift, "m")
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "m-spot1", "160")  # 24: misread
    record(shift, "CUSTOMER_WITHDRAWAL", "3000", "m-spot2", "172")  # 12: on track
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "m-spot3", "190")  # 18: another misread, not in a row with the first
    assert tariff()["mode"] == "learned"


def test_the_advice_endpoint(shift):
    from rest_framework.test import APIClient
    operator, session = shift
    client = APIClient()
    client.force_authenticate(operator)
    response = client.get(f"/api/v1/mpesa/transactions/commission-advice/?session={session.pk}&type=CUSTOMER_DEPOSIT&amount=500")
    assert response.status_code == 200 and response.json()["ask"] is True


def test_the_month_forecast_runs_the_pace_so_far_to_the_month_end(shift):
    import calendar
    from django.utils import timezone
    from apps.mpesa.commission_learning import forecast
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "f1", "100")  # the first reading measures nothing, but 1,000 is learned: 12
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "f2", "112")
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "f3", "124")  # 12 each: learned
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "f4")  # worked out: 12
    record(shift, "CUSTOMER_DEPOSIT", "500", "f5")  # not worked out: counted at the average, 12
    from datetime import date
    today = timezone.localdate()
    days_left = sum(1 for d in range(today.day + 1, calendar.monthrange(today.year, today.month)[1] + 1)
                    if date(today.year, today.month, d).weekday() != 6)  # closed on Sundays
    result = forecast()
    assert (result["so_far"], result["days_left"], result["unknown"]) == (Decimal("60.00"), days_left, 1)
    if today.weekday() != 6:
        assert result["daily"] == Decimal("60.00") and result["forecast"] == Decimal("60.00") * (1 + days_left)


def line(*steps, payouts=()):
    """line_total over ``steps``: (day of 2026 as "mm-dd hh", balance read or None, known commission or "?" or None)."""
    from datetime import date, datetime
    from types import SimpleNamespace
    from unittest.mock import patch
    from django.utils import timezone
    from apps.mpesa import commission_learning as learning
    at = lambda text: timezone.make_aware(datetime.strptime(f"2026-{text}", "%Y-%m-%d %H"))
    rows, results = [], {}
    for n, (moment, balance, value) in enumerate(steps, 1):
        rows.append(SimpleNamespace(pk=n, done_at=at(moment), commission_balance=D(balance), standing=value is not None))
        if value is not None:
            results[n] = (None, None) if value == "?" else (Decimal(value), "learned")
    with patch.object(learning, "earned", return_value=results), \
            patch("apps.mpesa.commission_check._payouts", return_value={1: [at(p) for p in payouts]}):
        return learning.line_total(({1: rows}, {}, None), date(2026, 12, 1), date(2026, 12, 31))


def D(value):
    return None if value is None else Decimal(value)


def test_the_month_follows_the_balance_when_work_was_not_entered():
    # Overnight the balance rose 100 with nothing entered; an amount not worked out is inside the rise around it.
    found = line(("12-02 08", "50", None), ("12-02 10", None, "10"), ("12-02 20", "60", None), ("12-03 08", "160", None),
                 ("12-03 09", None, "?"), ("12-03 12", "190", None), ("12-03 15", None, "10"))
    assert (found["total"], found["beyond"], found["parts"]["unknown"][1]) == (Decimal("150"), Decimal("130"), 0)


def test_the_first_reading_after_last_months_payout_is_this_month_so_far():
    found = line(("11-30 20", "2700", None), ("12-01 09", None, "60"), ("12-01 13", "47", None), ("12-02 08", "150", None))
    assert found["total"] == Decimal("150")


def test_a_payout_in_the_month_never_takes_commission_off():
    found = line(("12-02 08", "0", None), ("12-05 08", "500", None), ("12-06 09", None, "10"), ("12-06 10", "10", None), ("12-07 08", "40", None),
                 payouts=["12-06 08"])
    assert found["total"] == Decimal("540")
    found = line(("12-02 08", "100", None), ("12-05 08", "500", None), ("12-06 09", None, "10"), ("12-06 10", "10", None), ("12-07 08", "40", None))
    assert found["total"] == Decimal("440")  # not recorded, but the balance fell below where it was: paid out all the same
    found = line(("12-02 08", "0", None), ("12-06 09", None, "10"), ("12-06 10", "4", None), payouts=["12-06 08"])
    assert found["total"] == Decimal("10")  # recorded as paid: the rise says nothing, the transactions do


@pytest.mark.parametrize("misread", ["1900", "19"])
def test_one_misread_balance_does_not_move_the_month(misread):
    found = line(("12-02 08", "100", None), ("12-03 08", "190", None), ("12-04 08", misread, None), ("12-05 08", "200", None))
    assert found["total"] == Decimal("100")


def test_sundays_count_neither_in_the_pace_nor_in_the_days_left(shift):
    import calendar
    from datetime import date, datetime, time, timedelta
    from django.utils import timezone
    from apps.mpesa.commission_learning import forecast
    from apps.mpesa.models import MpesaTransaction
    first = (timezone.localdate().replace(day=1) - timedelta(days=1)).replace(day=1)  # last month: a whole week of it
    monday = first + timedelta(days=(7 - first.weekday()) % 7)
    saturday = monday + timedelta(days=5)
    for n, reading in enumerate(["100", "112", "124", "136", "148", "160", "172"]):
        record(shift, "CUSTOMER_WITHDRAWAL", "1000", f"s{n}", reading)  # 12 each, 84 in all
    MpesaTransaction.objects.update(occurred_at=timezone.make_aware(datetime.combine(monday, time(10))))
    result = forecast(timezone.make_aware(datetime.combine(saturday, time(18))))
    last = calendar.monthrange(first.year, first.month)[1]
    left = sum(1 for d in range(saturday.day + 1, last + 1) if date(first.year, first.month, d).weekday() != 6)
    assert result["so_far"] == Decimal("84.00")
    assert result["daily"] == Decimal("14.00")  # 84 over Monday to Saturday: six working days
    assert (result["days_left"], result["forecast"]) == (left, Decimal("84.00") + Decimal("14.00") * left)


def test_the_agency_analysis_counts_working_days_hours_sizes_and_commission(shift):
    from datetime import date
    from rest_framework.test import APIClient
    from apps.mpesa.analysis import working_days
    operator, session = shift
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "an1", "100")
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "an2", "112")
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "an3", "124")
    record(shift, "CUSTOMER_DEPOSIT", "7000", "an4")
    client = APIClient()
    client.force_authenticate(operator)
    data = client.get("/api/v1/mpesa/analysis/?days=12").json()
    assert data["working_days"] == 12 and len(data["days"]) == 12
    assert all(date.fromisoformat(day["date"]).weekday() != 6 for day in data["days"])  # never a Sunday
    assert working_days(date(2026, 10, 12), 2) == [date(2026, 10, 10), date(2026, 10, 12)]  # Saturday, then Monday
    from django.utils import timezone
    if timezone.localdate().weekday() != 6:
        today = data["days"][-1]
        assert (today["count"], Decimal(str(today["withdrawals"])), Decimal(str(today["deposits"])), Decimal(str(today["commission"]))) == (4, Decimal("3000"), Decimal("7000"), Decimal("36"))
        assert {row["label"]: row["count"] for row in data["sizes"]}["501 to 1,000"] == 3
        assert sum(row["count"] for row in data["hours"]) == 4
        assert data["unknown"] == 1  # the deposit: deposits not learned yet
        assert {row["kind"]: Decimal(str(row["amount"])) for row in data["commission_by_kind"]}["withdrawals"] == Decimal("36")


def test_a_shift_closes_with_its_commission_balance_next_to_what_was_expected(shift):
    """Every shift opens and closes with cash, float and commission; the closing reading is the next start."""
    from apps.mpesa.api import money_in_operation
    from apps.mpesa.services import reconcile_session
    operator, session = shift
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "c1", "100")
    record(shift, "CUSTOMER_WITHDRAWAL", "1500", "c2", "118")
    record(shift, "CUSTOMER_WITHDRAWAL", "1500", "c2b", "136")  # 1,500 earned 18 twice: learned
    record(shift, "CUSTOMER_WITHDRAWAL", "1500", "c3")  # unread: worked out as 18, so 154 is expected at the close
    with pytest.raises(ValidationError, match="below zero"):
        reconcile_session(session=session, user=operator, actual_cash="44500", actual_float="55500", commission_balance="-1")
    reconcile_session(session=session, user=operator, actual_cash="44500", actual_float="55500", commission_balance="160")
    session.refresh_from_db()
    assert (session.closing_commission_balance, session.closing_commission_expected) == (Decimal("160.00"), Decimal("154.00"))
    assert money_in_operation(session.outlet)["commission_balance"] == Decimal("160.00")  # the next shift opens from it


def test_the_dashboard_lists_each_recent_shifts_commission_newest_first(shift):
    from apps.mpesa.commission_learning import per_shift
    from apps.mpesa.services import reconcile_session
    operator, first = shift
    record(shift, "CUSTOMER_WITHDRAWAL", "1000", "p1", "100")
    record(shift, "CUSTOMER_WITHDRAWAL", "1500", "p2", "118")
    reconcile_session(session=first, user=operator, actual_cash="47500", actual_float="52500", commission_balance="118")
    second = open_session(outlet=first.outlet, operator=operator, opening_cash="47500", opening_float="52500", commission_balance="118")
    record((operator, second), "CUSTOMER_WITHDRAWAL", "2000", "p3", "140")
    rows = per_shift()
    assert [(row["id"], row["open"], row["earned"]) for row in rows] == [(second.pk, True, Decimal("22.00")), (first.pk, False, Decimal("18.00"))]
    assert rows[1]["unknown"] == 1  # the first withdrawal had nothing before it to measure from
