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
    _move(own, "DEPOSIT", "30000", date(2026, 10, 31), "own-in")
    _move(business, "DEPOSIT", "30000", date(2026, 11, 16), "business-in", whose="BUSINESS", business_amount=D("30000"))
    _move(own, "INTEREST", "100", date(2026, 11, 30), "earlier-guess")
    fund_statement.recount_interest(investment=own, user=owner, balance=D("60300"), month_end=date(2026, 11, 30),
                                    read_on=date(2026, 12, 1), key="fund-stmt-2026-11:interest")
    earned = {m.investment_id: m.amount for m in InvestmentMovement.objects.filter(kind="INTEREST", reversed_at__isnull=True)}
    # Own money was in all 30 days, the business's 15 (16-30 Nov): two thirds of the 300 to own, one third to the business.
    assert earned == {own.pk: D("200.00"), business.pk: D("100.00")}
    assert value(own) + value(business) == D("60300")
