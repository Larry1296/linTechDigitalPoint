"""A fund's statement laid over the app's records: each record takes the statement's date and number, the statement's
charges and a lump's lines are recorded, and the month's interest is shared again from the fund's dates."""
from datetime import date
from decimal import Decimal
import pytest
from django.contrib.auth.models import User
from apps.tenancy.context import organization_context
from apps.tenancy.models import Membership, Organization, OrganizationSubscription

pytestmark = pytest.mark.django_db
D = Decimal


@pytest.fixture
def owned():
    owner = User.objects.create_user("statement-owner", password="Safe-pass-1848")
    org = Organization.objects.create(name="Statement shop", slug="statement", owner=owner)
    Membership.objects.create(user=owner, organization=org, role="OWNER")
    OrganizationSubscription.objects.create(organization=org, status="ACTIVE")
    with organization_context(org):
        from apps.accounting.models import Investment
        from apps.core.models import Store
        Store.objects.create(name="Main")
        own = Investment.objects.create(name="CIC MMF", fund="CIC_MMF_KES", holder=Investment.OWN)
        yield owner, own


def _move(investment, kind, amount, day, key, **extra):
    from apps.accounting.models import InvestmentMovement
    fields = {"whose": "OWNER", "source": "OWNER", "business_amount": D("0"), **extra}
    return InvestmentMovement.objects.create(investment=investment, kind=kind, amount=D(amount), occurred_on=day, idempotency_key=key, **fields)


def _line(no, day, kind, amount):
    return {"no": no, "date": day, "kind": kind, "amount": D(amount), "tax": D("0")}


def test_records_take_the_statements_dates_in_the_order_sent_and_its_charges_and_lump_lines(owned):
    from apps.accounting import fund_statement
    from apps.accounting.investments import value_on
    owner, own = owned
    _move(own, "DEPOSIT", "50000", date(2026, 10, 31), "opening")
    first = _move(own, "DEPOSIT", "1000", date(2026, 11, 3), "first")
    second = _move(own, "DEPOSIT", "1000", date(2026, 11, 4), "second")
    out = _move(own, "WITHDRAWAL", "10000", date(2026, 11, 2), "out")
    lump = _move(own, "DEPOSIT", "4500", date(2026, 11, 2), "cic-align-2026-11-02")
    late = _move(own, "DEPOSIT", "300", date(2026, 11, 30), "late")
    rows = [_line("10", date(2026, 11, 2), "DEPOSIT", "1000"), _line("11", date(2026, 11, 2), "DEPOSIT", "1800"),
            _line("12", date(2026, 11, 2), "DEPOSIT", "1800"), _line("13", date(2026, 11, 2), "WITHDRAWAL", "100"),
            _line("14", date(2026, 11, 2), "WITHDRAWAL", "10000"), _line("20", date(2026, 11, 4), "DEPOSIT", "1000"),
            _line("21", date(2026, 11, 5), "DEPOSIT", "1000")]
    found = fund_statement.plan(own, rows, date(2026, 11, 1), date(2026, 11, 30))
    assert [(m.pk, l["no"]) for m, l in found["redate"]] == [(out.pk, "14"), (first.pk, "20"), (second.pk, "21")]
    assert [(m.pk, l["no"]) for m, l in found["charges"]] == [(out.pk, "13")]
    assert [(m.pk, [l["no"] for l in ls]) for m, ls in found["lumps"]] == [(lump.pk, ["10", "11", "12"])]
    assert found["left_lines"] == [] and [m.pk for m in found["left_records"]] == [late.pk]
    fund_statement.apply(found, user=owner, key="fund-stmt-2026-11")
    first.refresh_from_db(), second.refresh_from_db(), out.refresh_from_db(), lump.refresh_from_db()
    assert (first.occurred_on, first.reference, second.occurred_on, second.reference) == (date(2026, 11, 4), "20", date(2026, 11, 5), "21")
    assert lump.reversed_at and out.speed == "INSTANT" and out.charges.get().amount == D("100")
    # The fund's own balance at the end of each statement day.
    assert value_on(own, date(2026, 11, 2)) == D("50000") + D("4600") - D("10100")
    assert value_on(own, date(2026, 11, 4)) == D("45500") and value_on(own, date(2026, 11, 5)) == D("46500")


def test_interest_is_shared_again_between_business_and_own_from_the_funds_dates(owned):
    from apps.accounting import fund_statement
    from apps.accounting.investments import value
    from apps.accounting.models import Investment, InvestmentMovement
    owner, own = owned
    business = Investment.objects.create(name="CIC MMF BUSINESS ACCOUNT", fund="CIC_MMF_KES", holder=Investment.BUSINESS)
    # Dated as on the fund's statement: the fund had the money on these days.
    _move(own, "DEPOSIT", "30000", date(2026, 10, 31), "own-in", fund_dated=True)
    _move(business, "DEPOSIT", "30000", date(2026, 11, 16), "business-in", whose="BUSINESS", business_amount=D("30000"), fund_dated=True)
    _move(own, "INTEREST", "100", date(2026, 11, 30), "earlier-guess")
    fund_statement.recount_interest(investment=own, user=owner, balance=D("60300"), month_end=date(2026, 11, 30),
                                    read_on=date(2026, 12, 1), key="fund-stmt-2026-11:interest")
    earned = {m.investment_id: m.amount for m in InvestmentMovement.objects.filter(kind="INTEREST", reversed_at__isnull=True)}
    # Own money was in all 30 days, the business's 15 (16-30 Nov): two thirds of the 300 to own, one third to the business.
    assert earned == {own.pk: D("200.00"), business.pk: D("100.00")}
    assert value(own) + value(business) == D("60300")


# CIC's statement to 30 Nov 2026, October: (date, deposit + / withdrawal -), after a balance of 81,134.39 on 30 Sep.
OCTOBER = [(1, "-8000"), (1, "-100"), (2, "-100"), (2, "-9000"), (8, "140000"), (8, "-9000"), (8, "-100"), (19, "1400"), (19, "-100"),
           (19, "-5000"), (20, "-100"), (20, "-20000"), (21, "5500"), (22, "2000"), (23, "-100"), (23, "-1000"), (26, "-100"),
           (26, "-15200"), (28, "1200"), (29, "1000")]


def test_the_prediction_is_cics_own_interest_to_the_cent(owned):
    """CIC paid 1,071.86 (tax 160.78, so 911.08) for October 2026 at 8.10% while its page said 8.12%: the app learns the
    rate CIC pays from the interest recorded and works the month out as CIC does, to the cent."""
    from django.utils import timezone
    from apps.accounting.investment_interest import estimate_for, paid_gap, paid_months
    from apps.market.models import FundRateCheck
    owner, own = owned
    FundRateCheck.objects.create(fund="CIC_MMF_KES", status=FundRateCheck.APPLIED, annual_rate=D("8.12"), as_of=date(2026, 9, 1),
                                 source_url="https://ke.cicinsurancegroup.com/investment/", checked_at=timezone.now())
    _move(own, "DEPOSIT", "81134.39", date(2026, 9, 30), "opening", fund_dated=True)
    for n, (day, amount) in enumerate(OCTOBER):
        kind = "DEPOSIT" if not amount.startswith("-") else "WITHDRAWAL"
        _move(own, kind, amount.lstrip("-"), date(2026, 10, day), f"oct-{n}", fund_dated=True)
    _move(own, "INTEREST", "911.08", date(2026, 10, 31), "oct-interest")
    # October's rate, learned exactly from what CIC paid; December onwards earns the page's rate moved by the same gap.
    assert paid_months([own])[date(2026, 10, 1)].quantize(D("0.0001")) == D("8.1000") and abs(paid_gap([own]) + D("0.02")) < D("0.0001")
    october = estimate_for([own], today=date(2026, 10, 31), since=date(2026, 9, 30))
    assert (october["rate"], october["gross"], october["tax"], october["net"]) == (D("8.10"), D("1071.86"), D("160.78"), D("911.08"))


def test_cic_has_money_from_the_next_working_day():
    from apps.accounting.investment_interest import next_working_day
    assert next_working_day(date(2026, 11, 27)) == date(2026, 11, 30)  # Friday -> Monday
    assert next_working_day(date(2026, 11, 28)) == date(2026, 11, 30)  # Saturday -> Monday
    assert next_working_day(date(2026, 11, 30)) == date(2026, 12, 1)
    assert next_working_day(date(2026, 12, 24)) == date(2026, 12, 28)  # Christmas Friday, Boxing Day Saturday
    assert next_working_day(date(2027, 3, 25)) == date(2027, 3, 30)  # Good Friday and Easter Monday


def test_each_month_earns_the_rate_cic_paid_for_it_and_the_next_the_last_one_learned(owned):
    """November 2026: CIC added 1,543.14 (8.1031%, though October was 8.0999%): November is worked out at its own rate to
    the cent, and December is predicted at it, as no rule on the statement explains the difference."""
    from django.utils import timezone
    from apps.accounting.investment_interest import estimate_for, paid_months
    from apps.market.models import FundRateCheck
    owner, own = owned
    FundRateCheck.objects.create(fund="CIC_MMF_KES", status=FundRateCheck.APPLIED, annual_rate=D("8.12"), as_of=date(2026, 9, 1),
                                 source_url="https://ke.cicinsurancegroup.com/investment/", checked_at=timezone.now())
    _move(own, "DEPOSIT", "300000", date(2026, 10, 31), "in", fund_dated=True)
    _move(own, "INTEREST", "1700.00", date(2026, 11, 30), "nov")
    rate = paid_months([own])[date(2026, 11, 1)]
    november = estimate_for([own], today=date(2026, 11, 30), since=date(2026, 10, 31))
    assert november["net"] == D("1700.00") and rate.quantize(D("0.0001")) == D("8.1111")
    december = estimate_for([own], today=date(2026, 12, 31), since=date(2026, 11, 30))
    exact = D("301700") * 31 * rate / 36500
    assert december["gross"] == exact.quantize(D("0.01")) and december["net"] == (exact * D("0.85")).quantize(D("0.01"))


def test_cics_november_line_before_tax_tax_and_added_each_to_the_cent(owned):
    """CIC's statement of 2 Dec 2026, November: 1,814.76 before tax, 272.21 tax, and 1,542.54 added (each rounded from
    the unrounded interest). Knowing both figures, the app learns the rate and works out all three as CIC shows them."""
    from django.utils import timezone
    from apps.accounting.investment_interest import estimate_for
    from apps.market.models import FundRateCheck
    owner, own = owned
    FundRateCheck.objects.create(fund="CIC_MMF_KES", status=FundRateCheck.APPLIED, annual_rate=D("8.12"), as_of=date(2026, 9, 1),
                                 source_url="https://ke.cicinsurancegroup.com/investment/", checked_at=timezone.now())
    # Balances giving November's money-days on CIC's statement (8,177,614.10): 272,587.137 a day on average.
    _move(own, "DEPOSIT", "272587.14", date(2026, 10, 31), "in", fund_dated=True)
    _move(own, "INTEREST", "1542.54", date(2026, 11, 30), "nov", gross=D("1814.76"))
    november = estimate_for([own], today=date(2026, 11, 30), since=date(2026, 10, 31))
    assert (november["gross"], november["tax"], november["net"]) == (D("1814.76"), D("272.21"), D("1542.54"))


def test_money_sent_to_the_phone_matches_the_statement_with_its_charge_apart_or_in_one_line(owned):
    from apps.accounting import fund_statement
    owner, own = owned
    _move(own, "DEPOSIT", "50000", date(2026, 11, 30), "opening")
    plain = _move(own, "WITHDRAWAL", "10000", date(2026, 12, 2), "plain")
    phone = _move(own, "WITHDRAWAL", "5000", date(2026, 12, 3), "phone", speed="PHONE")
    charge = _move(own, "WITHDRAWAL", "13", date(2026, 12, 3), "phone:charge", charge_of=phone)
    rows = [_line("30", date(2026, 12, 2), "WITHDRAWAL", "10000"), _line("31", date(2026, 12, 2), "WITHDRAWAL", "13"),
            _line("40", date(2026, 12, 4), "WITHDRAWAL", "5013")]
    found = fund_statement.plan(own, rows, date(2026, 12, 1), date(2026, 12, 31))
    assert [(m.pk, l["no"]) for m, l in found["redate"]] == [(plain.pk, "30"), (phone.pk, "40"), (charge.pk, "40")]
    assert found["left_lines"] == [] and found["left_records"] == []
    fund_statement.apply(found, user=owner, key="dec")
    plain.refresh_from_db()
    assert plain.speed == "PHONE" and plain.charges.get().amount == D("13")
