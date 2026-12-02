"""The fund's interest rate, recorded once a month, and what the money is estimated to have earned since the last statement.

Money market funds such as CIC's quote a yearly rate and work interest out every day on the balance (rate ÷ 365), adding
it to the account at the end of each month after withholding tax (15% in Kenya), so it earns interest from then on.
The estimate follows the same rule using the rates recorded here. It is only a guide: the books change only when a
statement balance is recorded, and the difference from what the app expects becomes interest (see investments.py).
"""
import calendar
from datetime import date, timedelta
from decimal import Decimal
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from apps.tenancy.transactions import lock_business
from .investments import SIGN, record_statement, value
from .ledger import money
from .models import Investment, InvestmentMovement, InvestmentRate
from .services import audit

ZERO = Decimal("0")
CENT = Decimal("0.01")


def month_of(day):
    return day.replace(day=1)


def current_rate(investment):
    return investment.rates.order_by("-month").first()


def rate_now(investment, today=None):
    """The yearly rate the money earns today, or None: for an account that follows a fund, the fund's published rate moved
    by the gap its last statement showed (paid_gap)."""
    rates = paid_timeline([investment])
    return _rate_for(rates, today or timezone.localdate()) if rates else None


def due(investment, today=None):
    """True when the investment holds money and nobody has recorded this month's rate yet.

    An account that follows a fund's published rate is never due while that rate is current: the app keeps it up.
    """
    today = today or timezone.localdate()
    if value(investment) <= 0:
        return False
    if investment.fund:
        from .fund_rates import is_fresh, latest
        if is_fresh(latest(investment.fund)):
            return False
    return not investment.rates.filter(month=month_of(today)).exists()


def timeline(investment):
    """[(from_date, yearly rate)], oldest first: the rates typed in for each month and, for an account that follows a
    fund, every rate the fund published from its own date (so a change mid-month counts from the right day)."""
    published = []
    if investment.fund:
        from .fund_rates import history
        published = history(investment.fund)
    monthly = investment.rates.order_by("month")
    if published:
        monthly = monthly.filter(automatic=False)  # the fund's own dated rates replace the copies written into each month
    # On the same date a published rate comes after (and so wins over) a month's typed-in rate.
    rows = [(r.month, 0, r.annual_rate) for r in monthly] + [(day, 1, rate) for day, rate in published]
    return [(day, rate) for day, _, rate in sorted(rows, key=lambda row: (row[0], row[1]))]


def earnings(balance, annual_rate, tax_rate):
    """What a balance earns at a yearly rate: a day, an average month and a year, before and after withholding tax.

    Interest is worked out daily (rate ÷ 365) and added each month end after tax, so over a year it earns interest on
    its own interest: the year is twelve months compounded on the after-tax interest, as the fund pays it.
    """
    balance, rate = Decimal(balance or 0), Decimal(annual_rate or 0) / 100
    keep = 1 - Decimal(tax_rate or 0) / 100

    def split(gross):
        gross = gross.quantize(CENT)
        net = (gross * keep).quantize(CENT)
        return {"gross": gross, "tax": gross - net, "net": net}
    year_net = balance * ((1 + rate / 12 * keep) ** 12 - 1)
    return {"balance": balance.quantize(CENT), "annual_rate": Decimal(annual_rate or 0), "day": split(balance * rate / 365),
            "month": split(balance * rate / 12), "year": split(year_net / keep if keep else balance * rate)}


def _rate_for(rates, day):
    """The rate recorded for the day's month, else the latest before it, else the earliest known."""
    chosen = rates[0][1]
    for month, rate in rates:
        if month <= day:
            chosen = rate
    return chosen


def last_check(investment, today=None, live=None):
    """The last time the app's figure was set from a statement: a statement that changed it, or a check that agreed with
    it; the first money put in when there has been none."""
    today = today or timezone.localdate()
    live = live if live is not None else list(investment.movements.filter(reversed_at__isnull=True).order_by("occurred_on", "pk"))
    checks = [m.occurred_on for m in live if m.kind in {InvestmentMovement.INTEREST, InvestmentMovement.FEE}]
    checks += list(investment.rates.filter(statement_balance__isnull=False).values_list("recorded_on", flat=True))
    since = max(checks) if checks else (live[0].occurred_on if live else today)
    return min(since, today)


# How a fund works interest out, as its statements show (CIC, Aug-Nov 2026): every day's closing balance earns the
# yearly rate ÷ 365; the month's interest is rounded to the cent once, at the month end; the withholding tax is that
# interest × the tax rate, rounded to the cent; the rest is added to the account and earns from the next day.

def _month_interest(rate_days, tax_rate):
    """(gross, tax) for a month from the sum of each day's balance × its yearly rate (in %)."""
    gross = (rate_days / 100 / 365).quantize(CENT)
    return gross, (gross * Decimal(tax_rate) / 100).quantize(CENT)


def _easter(year):
    """Easter Sunday (the Gregorian computus)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


def kenya_holidays(year):
    """Kenya's public holidays that fall on fixed dates or follow Easter (a Sunday holiday is kept on the Monday). Eid
    al-Fitr follows the moon and is announced each year, so it is not here."""
    fixed = [date(year, 1, 1), date(year, 5, 1), date(year, 6, 1), date(year, 10, 10), date(year, 10, 20), date(year, 12, 12),
             date(year, 12, 25), date(year, 12, 26)]
    days = set(fixed) | {_easter(year) - timedelta(days=2), _easter(year) + timedelta(days=1)}
    for day in fixed:
        if day.weekday() == 6:
            moved = day + timedelta(days=1)
            while moved in days:
                moved += timedelta(days=1)
            days.add(moved)
    return days


def next_working_day(day):
    day += timedelta(days=1)
    while day.weekday() >= 5 or day in kenya_holidays(day.year):
        day += timedelta(days=1)
    return day


def counts_from(movement, fund=""):
    """The day the fund starts counting a record. A fund that credits money the next working day (CIC) counts a deposit
    from then, unless its date already is the fund's own (from its statement) or it only moves money on paper here
    (whose it is, or which of the app's accounts holds it). Money taken out counts on its own day. Interest (and fees)
    the fund adds at the end of a day earn from the next day: the month's interest is on the month's own closing
    balances, not on itself."""
    from .fund_rates import FUNDS
    from .fund_statement import PAPER
    if movement.kind in (InvestmentMovement.INTEREST, InvestmentMovement.FEE) and movement.charge_of_id is None:
        return movement.occurred_on + timedelta(days=1)
    if (movement.kind != InvestmentMovement.DEPOSIT or movement.fund_dated or FUNDS.get(fund, {}).get("credits") != "next_working_day"
            or movement.idempotency_key.startswith(PAPER)):
        return movement.occurred_on
    return next_working_day(movement.occurred_on)


def _live_of(accounts):
    return list(InvestmentMovement.objects.filter(investment__in=accounts, reversed_at__isnull=True).order_by("occurred_on", "pk"))


def _month_end(day):
    return day.day == calendar.monthrange(day.year, day.month)[1]


def paid_gap(accounts, live=None):
    """How far the rate the fund paid at its last month end was from the rate it published, in points (CIC paid 8.10%
    while its page said 8.12%: -0.02). Worked out from the interest recorded for that month on the whole real account;
    0 when there is none yet, the account follows no fund, or the gap is too large to be the fund's (a record missing)."""
    if not accounts or not accounts[0].fund:
        return ZERO
    from .fund_rates import history
    published = [(day, rate) for day, rate in history(accounts[0].fund)]
    live = live if live is not None else _live_of(accounts)
    earned = [m for m in live if m.kind == InvestmentMovement.INTEREST and _month_end(m.occurred_on)]
    if not published or not earned:
        return ZERO
    end = max(m.occurred_on for m in earned)
    net = sum((m.amount for m in earned if m.occurred_on == end), ZERO)
    keep = 1 - Decimal(str(accounts[0].tax_rate)) / 100
    fund = accounts[0].fund
    dated = [(counts_from(m, fund), SIGN[m.kind] * m.amount, m) for m in live]
    day, balance_days, rate_days = end.replace(day=1), ZERO, ZERO
    while day <= end:
        held = sum((amount for on, amount, m in dated if on <= day and not (m.kind == InvestmentMovement.INTEREST and m.occurred_on == end)), ZERO)
        if held > 0:
            balance_days += held
            rate_days += held * _rate_for(published, day)
        day += timedelta(days=1)
    if not balance_days or not keep:
        return ZERO
    paid = net / keep * 36500 / balance_days
    gap = (paid - rate_days / balance_days).quantize(CENT)
    return gap if abs(gap) <= Decimal("0.5") else ZERO


def paid_timeline(accounts, live=None):
    """[(from_date, yearly rate)] the money earns: the published rates moved by the gap the fund's last statement showed."""
    rates = timeline(accounts[0]) if accounts else []
    if not rates:
        return []
    from .investments import same_fund_account
    whole = same_fund_account(accounts[0])
    # The gap is the real account's: the fund pays on all of it, however the app splits it into accounts.
    gap = paid_gap(whole, live if [a.pk for a in whole] == [a.pk for a in accounts] else None)
    return [(day, rate + gap) for day, rate in rates]


def _joint_since(accounts, live, today):
    """The last month end the fund's interest was recorded on the real account, else the first money put in."""
    earned = [m.occurred_on for m in live if m.kind in {InvestmentMovement.INTEREST, InvestmentMovement.FEE}]
    if len(accounts) == 1:
        return last_check(accounts[0], today, live)
    since = max(earned) if earned else (live[0].occurred_on if live else today)
    return min(since, today)


def estimate_for(accounts, today=None, since=None):
    """Interest estimated to have built up on accounts (one real account at the fund) since the last statement, worked
    out as the fund does, or None without a rate. {since, days, rate, gross, tax, net, value}: value is what the app
    records now plus the estimated interest after tax."""
    today = today or timezone.localdate()
    live = _live_of(accounts)
    rates = paid_timeline(accounts, live)
    if not rates or not live:
        return None
    since = since or _joint_since(accounts, live, today)
    fund = accounts[0].fund
    tax_rate = accounts[0].tax_rate
    changes, balance = {}, ZERO
    for m in live:
        on = counts_from(m, fund)
        if on <= since:
            balance += SIGN[m.kind] * m.amount
        else:
            changes[on] = changes.get(on, ZERO) + SIGN[m.kind] * m.amount
    gross = tax = credited = rate_days = ZERO
    day = since
    while day < today:
        day += timedelta(days=1)
        balance += changes.get(day, ZERO)
        if balance + credited > 0:
            rate_days += (balance + credited) * _rate_for(rates, day)
        if _month_end(day):
            month_gross, month_tax = _month_interest(rate_days, tax_rate)
            gross, tax, credited, rate_days = gross + month_gross, tax + month_tax, credited + month_gross - month_tax, ZERO
    month_gross, month_tax = _month_interest(rate_days, tax_rate)
    gross, tax = gross + month_gross, tax + month_tax
    held = sum((value(a) for a in accounts), ZERO)
    return {"since": since, "days": (today - since).days, "rate": _rate_for(rates, today), "gross": gross,
            "tax": tax, "net": gross - tax, "value": (held + gross - tax).quantize(CENT)}


def estimate(investment, today=None):
    """Interest estimated to have built up in one account since it was last checked against a statement, or None
    without a rate (see estimate_for)."""
    return estimate_for([investment], today=today)


def day_by_day(investment, today=None):
    """Every day from the first money put in to today, newest first, as the estimate works it out:
    {date, rate, invested, moved, interest, statement, interest_so_far, value}.

    invested is the money in the fund from you (put in less taken out) and moved what went in (or out, below zero) that
    day; interest is what the day added after tax, and value the total after it. A day a statement was recorded starts
    again from the statement's figure (statement is True; interest is then the interest or fees the statement showed),
    so from the last statement on it is exactly the estimate and today's value is the estimated value. Money earns from
    the day the fund counts it (counts_from), at the rate the fund pays.
    """
    today = today or timezone.localdate()
    every = _live_of([investment])
    rates = paid_timeline([investment], every)
    live = [m for m in every if m.occurred_on <= today]
    if not rates or not live:
        return []
    checks = {m.occurred_on for m in live if m.kind in {InvestmentMovement.INTEREST, InvestmentMovement.FEE}}
    checks |= set(investment.rates.filter(statement_balance__isnull=False).values_list("recorded_on", flat=True))
    recorded_on, moved_on, earning_on = {}, {}, {}
    for m in live:
        recorded_on[m.occurred_on] = recorded_on.get(m.occurred_on, ZERO) + SIGN[m.kind] * m.amount
        on = counts_from(m, investment.fund)
        earning_on[on] = earning_on.get(on, ZERO) + SIGN[m.kind] * m.amount
        if m.kind in {InvestmentMovement.DEPOSIT, InvestmentMovement.WITHDRAWAL}:
            moved_on[m.occurred_on] = moved_on.get(m.occurred_on, ZERO) + SIGN[m.kind] * m.amount
    tax_rate = investment.tax_rate
    recorded = earning = invested = worth = ZERO
    rows = []
    day = live[0].occurred_on
    while day <= today:
        recorded += recorded_on.get(day, ZERO)
        earning += earning_on.get(day, ZERO)
        moved = moved_on.get(day, ZERO)
        invested += moved
        rate = _rate_for(rates, day)
        before = worth
        if not rows or day in checks:
            # The first day, or a statement: the app's recorded figure, and the estimate starts again from the next day.
            done = credited = rate_days = ZERO
            worth = recorded
        else:
            if earning + credited > 0:
                rate_days += (earning + credited) * rate
            month_gross, month_tax = _month_interest(rate_days, tax_rate)
            worth = recorded + done + month_gross - month_tax
            if _month_end(day):
                done, credited, rate_days = done + month_gross - month_tax, credited + month_gross - month_tax, ZERO
        rows.append({"date": day, "rate": rate, "invested": invested, "moved": moved, "interest": worth - before - moved,
                     "statement": day in checks, "interest_so_far": worth - invested, "value": worth})
        day += timedelta(days=1)
    return rows[::-1]


def sides(accounts, start, end):
    """(business money-days, own money-days) of the real account from start to end, each day's closing balance counted
    from the day the fund counts each record; an account's side below zero counts as nothing."""
    from .investments import _business
    fund = accounts[0].fund if accounts else ""
    dated = {a.pk: [(counts_from(m, fund), SIGN[m.kind] * m.amount, SIGN[m.kind] * _business(m)) for m in _live_of([a])] for a in accounts}
    business = own = ZERO
    day = start
    while day <= end:
        for rows in dated.values():
            held = sum((amount for on, amount, _ in rows if on <= day), ZERO)
            mine = sum((part for on, _, part in rows if on <= day), ZERO)
            business += max(mine, ZERO)
            own += max(held - mine, ZERO)
        day += timedelta(days=1)
    return business, own


def statement_checks(investment):
    """Each statement recorded, newest first, next to what the app predicted for the same date:
    {date, label, since, predicted, actual, difference}. actual is the interest the statement showed (below zero for fees
    or a loss); predicted is None for statements recorded before the app kept its prediction."""
    rows = []
    for m in investment.movements.filter(reversed_at__isnull=True, statement_balance__isnull=False).order_by("-occurred_on", "-pk"):
        actual = SIGN[m.kind] * m.amount
        predicted = m.predicted_interest
        rows.append({"id": m.pk, "date": m.occurred_on, "label": month_label(m.occurred_on), "since": m.predicted_since,
                     "statement_balance": m.statement_balance, "predicted": predicted, "actual": actual,
                     "difference": None if predicted is None else actual - predicted})
    return rows


@transaction.atomic
def record_month(*, investment, user, annual_rate, key, balance=None, note=""):
    """This month's check: the rate the fund quotes now and, if known, the balance it shows.

    A balance different from what the app expects is recorded as interest (or fees) from the statement. Recording the
    rate again in the same month corrects it.
    """
    lock_business()
    investment = Investment.objects.select_for_update().get(pk=investment.pk)
    rate = Decimal(str(annual_rate)).quantize(Decimal("0.001"))
    if rate < 0 or rate > 100:
        raise ValidationError("Enter the yearly rate as a percentage between 0 and 100, e.g. 13.25.")
    today = timezone.localdate()
    note = str(note or "").strip()
    if balance not in (None, ""):
        balance = money(balance)
        if balance != value(investment):
            record_statement(investment=investment, user=user, balance=balance, key=f"{key}:statement", occurred_on=today,
                             note=note or "Monthly check")
    else:
        balance = None
    existing = investment.rates.filter(month=month_of(today)).first()
    if existing:
        InvestmentRate.objects.filter(pk=existing.pk).update(
            annual_rate=rate, recorded_on=today, note=note, created_by=user,
            statement_balance=balance if balance is not None else existing.statement_balance)
        audit(investment, user, f"{investment.name} rate for {today:%B %Y} corrected from {existing.annual_rate}% to {rate}%")
        existing.refresh_from_db()
        return existing
    record = InvestmentRate.objects.create(investment=investment, month=month_of(today), annual_rate=rate, statement_balance=balance,
                                           recorded_on=today, note=note, created_by=user)
    audit(investment, user, f"{investment.name} rate for {today:%B %Y}: {rate}% a year")
    return record


def first_rate(*, investment, user, annual_rate):
    """The rate given when the account is added, so estimates can start straight away."""
    if annual_rate in (None, ""):
        return None
    return record_month(investment=investment, user=user, annual_rate=annual_rate, key=f"opening-rate:{investment.pk}")


def month_label(day):
    return date(day.year, day.month, 1).strftime("%B %Y")
