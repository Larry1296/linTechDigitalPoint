"""Typing in what the fund's own app shows (e.g. CIC's): the difference from what is recorded is the interest the fund
added at the month end, shared between the business's account and the owner's own by whose money earned it."""
from datetime import timedelta
from decimal import Decimal
import pytest
from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.test import APIClient
from apps.accounting.models import Investment, InvestmentMovement
from apps.core.models import Store
from apps.tenancy.context import organization_context
from apps.tenancy.models import Membership, Organization, OrganizationSubscription

pytestmark = pytest.mark.django_db
D = Decimal


@pytest.fixture
def cic():
    """One real CIC account kept as two here: the owner's own 300,000 and the business's 30,000, both in since the
    first of last month."""
    owner = User.objects.create_user("cic-app", password="Safe-pass-1848")
    org = Organization.objects.create(name="CIC app shop", slug="cic-app", owner=owner)
    Membership.objects.create(user=owner, organization=org, role="OWNER")
    OrganizationSubscription.objects.create(organization=org, status="ACTIVE")
    with organization_context(org):
        Store.objects.create(name="Main")
    client = APIClient()
    client.force_login(owner)
    own = client.post("/api/v1/accounting/investments/", {"name": "CIC MMF", "holder": "OWN"}, format="json").json()["id"]
    business = client.post("/api/v1/accounting/investments/", {"name": "CIC MMF BUSINESS ACCOUNT"}, format="json").json()["id"]
    start = (timezone.localdate().replace(day=1) - timedelta(days=1)).replace(day=1)
    for pk, amount, source in ((own, "300000", "OWNER"), (business, "30000", "CAPITAL")):
        moved = client.post(f"/api/v1/accounting/investments/{pk}/move/", {"kind": "DEPOSIT", "amount": amount, "source": source,
                            "occurred_on": str(start), "idempotency_key": f"in-{pk}"}, format="json")
        assert moved.status_code == 201, moved.content
    return client, org, own, business


def _app(client, pk, balance, **extra):
    return client.post(f"/api/v1/accounting/investments/{pk}/app-balance/", {"balance": balance, **extra}, format="json")


def test_the_interest_the_fund_added_is_shared_by_whose_money_earned_it(cic):
    client, org, own, business = cic
    last_month_end = timezone.localdate().replace(day=1) - timedelta(days=1)
    seen = _app(client, own, "331000", preview=True)
    assert seen.status_code == 200, seen.content
    seen = seen.json()
    assert (D(str(seen["expected"])), D(str(seen["interest"])), seen["day"], seen["warning"]) == (D("330000"), D("1000"), str(last_month_end), "")
    # The business had 30,000 of the 330,000 every day of the month: 1/11 of the interest.
    assert {p["investment"]: D(str(p["amount"])) for p in seen["parts"]} == {business: D("90.91"), own: D("909.09")}
    with organization_context(org):
        assert not InvestmentMovement.objects.filter(kind="INTEREST").exists()  # a preview records nothing

    done = _app(client, business, "331000", idempotency_key="cic-dec")  # either account's button does the same
    assert done.status_code == 201, done.content
    with organization_context(org):
        rows = {m.investment_id: m for m in InvestmentMovement.objects.filter(kind="INTEREST")}
        assert (rows[business].amount, rows[business].business_amount, rows[business].occurred_on) == (D("90.91"), D("90.91"), last_month_end)
        assert (rows[own].amount, rows[own].business_amount, rows[own].whose) == (D("909.09"), D("0"), "OWNER")
        assert "app showed 331,000.00" in rows[own].note
        from apps.accounting import statements
        books = statements.balances()
        # Only the business's share is the business's profit; the owner's own interest stays out of the books.
        assert -books["4910"]["balance"] == D("90.91")
    # The same click again records nothing new, and the fund's figure now agrees.
    assert _app(client, own, "331000", idempotency_key="cic-dec").status_code == 201
    with organization_context(org):
        assert InvestmentMovement.objects.filter(kind="INTEREST").count() == 2
    again = _app(client, own, "331000", preview=True).json()
    assert D(str(again["interest"])) == 0 and "already has" in again["warning"]
    assert _app(client, own, "331000", idempotency_key="cic-again").status_code == 400


def test_a_balance_below_the_records_says_a_move_is_likely_missing(cic):
    client, _, own, _ = cic
    seen = _app(client, own, "320000", preview=True).json()
    assert D(str(seen["interest"])) == D("-10000") and "withdrawal has not been recorded" in seen["warning"]


def test_only_accounts_at_the_same_fund_account_are_one(cic):
    client, org, own, business = cic
    other = client.post("/api/v1/accounting/investments/", {"name": "CIC MMF 2", "holder": "OWN", "account_number": "0002"},
                        format="json").json()["id"]
    with organization_context(org):
        from apps.accounting.investments import same_fund_account
        assert {a.pk for a in same_fund_account(Investment.objects.get(pk=own))} == {own, business}
        assert [a.pk for a in same_fund_account(Investment.objects.get(pk=other))] == [other]
