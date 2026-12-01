"""A cost paid from the M-Pesa float or agency cash, the business's account or the owner's own account: the place it
came from goes down, at the time it was paid (now unless changed), and cancelling puts the money back."""
from datetime import timedelta
from decimal import Decimal
import pytest
from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.test import APIClient
from apps.core.models import Store
from apps.tenancy.context import organization_context
from apps.tenancy.models import Membership, Organization, OrganizationSubscription

pytestmark = pytest.mark.django_db
D = Decimal


@pytest.fixture
def shop():
    owner = User.objects.create_user("spender", password="Safe-pass-1848")
    org = Organization.objects.create(name="Spending shop", slug="spending", owner=owner)
    Membership.objects.create(user=owner, organization=org, role="OWNER")
    OrganizationSubscription.objects.create(organization=org, status="ACTIVE")
    with organization_context(org):
        from apps.accounting.models import ExpenseCategory
        from apps.mpesa.models import MpesaOutlet
        from apps.mpesa.services import open_session
        outlet = MpesaOutlet.objects.create(store=Store.objects.create(name="Main"), display_name="Agent till")
        session = open_session(outlet=outlet, operator=owner, opening_cash="10000", opening_float="20000")
        rent = ExpenseCategory.objects.create(name="Rent")
    client = APIClient()
    client.force_login(owner)
    start = timezone.localdate() - timedelta(days=3)
    own = client.post("/api/v1/accounting/investments/", {"name": "CIC MMF", "holder": "OWN"}, format="json").json()["id"]
    business = client.post("/api/v1/accounting/investments/", {"name": "CIC MMF BUSINESS ACCOUNT"}, format="json").json()["id"]
    for pk, amount, source in ((own, "50000", "OWNER"), (business, "30000", "CAPITAL")):
        assert client.post(f"/api/v1/accounting/investments/{pk}/move/", {"kind": "DEPOSIT", "amount": amount, "source": source,
                           "occurred_on": str(start), "idempotency_key": f"in-{pk}"}, format="json").status_code == 201
    return client, org, session, rent, own, business


def _spend(client, rent, method, key, **extra):
    return client.post("/api/v1/accounting/expenses/", {"category": rent.pk, "business_unit": "SHOP", "payment_method": method, "amount": "1500",
                       "description": f"Rent via {method}", "idempotency_key": key, **extra}, format="json")


def _books(org):
    with organization_context(org):
        from apps.accounting import statements
        return statements.balances()


def _value(client, pk, field):
    return D(str(next(i for i in client.get("/api/v1/accounting/investments/").json()["investments"] if i["id"] == pk)[field]))


def test_paid_from_the_float_the_shift_expects_less_and_cancelling_puts_it_back(shop):
    client, org, session, rent, *_ = shop
    paid = _spend(client, rent, "AGENCY_FLOAT", "float-rent")
    assert paid.status_code == 201, paid.content
    row = paid.json()
    assert (row["status"], row["paid_from"]) == ("PAID", "the M-Pesa float")
    with organization_context(org):
        from apps.mpesa.services import session_balances
        assert session_balances(session) == (D("10000.00"), D("18500.00"))
    books = _books(org)
    assert books["1310"]["balance"] == D("-1500.00") and books["2150"]["balance"] == 0  # out of the float, nothing left owing
    with organization_context(org):
        from apps.accounting.investments import business_places
        assert sum((row["expected"] for row in business_places()), D("0")) == 0  # the drawer, till and bank are untouched
    assert client.post(f"/api/v1/accounting/expenses/{row['id']}/cancel/", {"reason": "Wrong"}, format="json").status_code in (200, 201)
    with organization_context(org):
        assert session_balances(session) == (D("10000.00"), D("20000.00"))
    assert _books(org)["1310"]["balance"] == 0


def test_paid_from_agency_cash_at_a_time_given(shop):
    client, org, session, rent, *_ = shop
    from apps.mpesa.models import MpesaSession
    with organization_context(org):
        MpesaSession.objects.filter(pk=session.pk).update(opened_at=timezone.now() - timedelta(hours=2))
        session.refresh_from_db()
    at = timezone.now() - timedelta(minutes=5)
    paid = _spend(client, rent, "AGENCY_CASH", "cash-rent", paid_at=at.isoformat())
    assert paid.status_code == 201, paid.content
    assert abs(timezone.datetime.fromisoformat(paid.json()["paid_at"].replace("Z", "+00:00")) - at) < timedelta(seconds=1)
    with organization_context(org):
        from apps.mpesa.services import session_balances
        assert session_balances(session) == (D("8500.00"), D("20000.00"))
    early = _spend(client, rent, "AGENCY_CASH", "early-rent", paid_at=(session.opened_at - timedelta(hours=1)).isoformat())
    assert early.status_code == 400 and "during this shift" in str(early.json())
    future = _spend(client, rent, "CASH", "future-rent", paid_at=(timezone.now() + timedelta(hours=2)).isoformat())
    assert future.status_code == 400 and "future" in str(future.json())


def test_paid_from_the_business_account(shop):
    client, org, _, rent, _, business = shop
    paid = _spend(client, rent, "INVESTMENT", "biz-rent", investment_id=business)
    assert paid.status_code == 201, paid.content
    assert paid.json()["paid_from"] == "CIC MMF BUSINESS ACCOUNT (the business account)"
    assert _value(client, business, "shop_value") == D("28500.00")
    assert _books(org)["1400"]["balance"] == D("28500.00")


def test_paid_from_the_owners_own_account_is_their_money_put_into_the_business(shop):
    client, org, _, rent, own, _ = shop
    before = _books(org)
    paid = _spend(client, rent, "INVESTMENT", "own-rent", investment_id=own)
    assert paid.status_code == 201, paid.content
    assert _value(client, own, "owner_value") == D("48500.00")
    books = _books(org)
    assert books["3000"]["balance"] - before["3000"]["balance"] == D("-1500.00")  # the owner's stake in the business went up
    assert books["1400"]["balance"] == before["1400"]["balance"]  # the business's own investment is untouched
    row = paid.json()
    assert client.post(f"/api/v1/accounting/expenses/{row['id']}/cancel/", {"reason": "Wrong"}, format="json").status_code in (200, 201)
    assert _value(client, own, "owner_value") == D("50000.00")
    assert _books(org)["3000"]["balance"] == before["3000"]["balance"]


def test_a_bill_paid_later_from_the_float(shop):
    client, org, session, rent, *_ = shop
    owed = _spend(client, rent, "CASH", "owed-rent", paid=False).json()
    pay = client.post(f"/api/v1/accounting/expenses/{owed['id']}/pay/", {"amount": "1500", "payment_method": "AGENCY_FLOAT",
                      "idempotency_key": "pay-owed"}, format="json")
    assert pay.status_code == 201, pay.content
    assert pay.json()["status"] == "PAID"
    with organization_context(org):
        from apps.mpesa.services import session_balances
        assert session_balances(session) == (D("10000.00"), D("18500.00"))


def test_the_desk_cannot_post_or_undo_an_agency_expense_itself(shop):
    client, org, session, rent, *_ = shop
    assert client.post("/api/v1/mpesa/transactions/", {"session": session.pk, "transaction_type": "EXPENSE", "amount": "1",
                       "idempotency_key": "desk"}, format="json").status_code == 400
