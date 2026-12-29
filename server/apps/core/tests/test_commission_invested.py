"""Commission Safaricom paid into the agency and kept in its float is profit waiting to be invested (2026-12-01, owner:
"the commission earned in mpesa was never invested and i dont see anywhere you are telling me to invest it")."""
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
def kept():
    owner = User.objects.create_user("kept-owner", password="Safe-pass-1848")
    org = Organization.objects.create(name="Kept shop", slug="kept", owner=owner)
    Membership.objects.create(user=owner, organization=org, role="OWNER")
    OrganizationSubscription.objects.create(organization=org, status="ACTIVE")
    with organization_context(org):
        from apps.mpesa.models import MpesaOutlet
        from apps.mpesa.services import open_session
        outlet = MpesaOutlet.objects.create(store=Store.objects.create(name="Main"), display_name="Agent till")
        session = open_session(outlet=outlet, operator=owner, opening_cash="10000", opening_float="20000")
    client = APIClient()
    client.force_login(owner)
    last_month = (timezone.localdate().replace(day=1) - timedelta(days=1)).replace(day=1)
    made = client.post("/api/v1/mpesa/commission/", {"outlet": outlet.pk, "period": str(last_month), "amount": "2638", "reference": "",
                       "settlement_method": "AGENCY_FLOAT", "idempotency_key": "nov"}, format="json")
    assert made.status_code == 201, made.content
    business = client.post("/api/v1/accounting/investments/", {"name": "CIC MMF BUSINESS ACCOUNT"}, format="json").json()["id"]
    return client, org, session, business


def test_commission_kept_in_the_float_is_shown_and_invested_with_what_was_sold(kept):
    client, org, session, business = kept
    page = client.get("/api/v1/accounting/investments/").json()
    assert [(row["label"], D(str(row["amount"])), row["shift"]) for row in page["agency_commission"]] == [("Agent till", D("2638.00"), session.pk)]
    reminder = client.get("/api/v1/accounting/investments/reminder/").json()
    assert D(str(reminder["commission"][0]["amount"])) == D("2638.00")  # the dashboard says so too

    put = client.post("/api/v1/accounting/investments/sold/", {"business_fund": business, "profit": 0, "commission_from": "FLOAT",
                      "idempotency_key": "invest-1"}, format="json")
    assert put.status_code == 201, put.content
    assert D(str(put.json()["business"])) == D("2638.00")
    with organization_context(org):
        from apps.mpesa.services import session_balances
        assert session_balances(session) == (D("10000.00"), D("20000.00"))  # the float is back to the agency's own money
        from apps.accounting import statements
        books = statements.balances()
        assert books["1400"]["balance"] == D("2638.00") and books["4010"]["balance"] == D("-2638.00")  # counted once, now invested
        assert books["1310"]["balance"] == 0  # the commission went into the float and out again
        assert {r["key"]: r for r in statements.reconciliation()}["agency_float"]["reconciled"]
    page = client.get("/api/v1/accounting/investments/").json()
    assert page["agency_commission"] == [] and D(str(page["business_in_places"])) == 0

    # Undone while the shift is open, the commission goes back into the float, waiting again.
    movement = next(m for i in page["investments"] for m in i["movements"] if i["id"] == business)
    assert client.post(f"/api/v1/accounting/investments/movements/{movement['id']}/undo/", {"reason": "Wrong day"}, format="json").status_code == 200
    with organization_context(org):
        assert session_balances(session) == (D("10000.00"), D("22638.00"))
        assert statements.balances()["1400"]["balance"] == 0
    page = client.get("/api/v1/accounting/investments/").json()
    assert D(str(page["agency_commission"][0]["amount"])) == D("2638.00") and D(str(page["business_in_places"])) == 0


def test_commission_taken_as_cash_comes_out_of_the_drawer_and_needs_an_open_shift(kept):
    client, org, session, business = kept
    from apps.mpesa.models import MpesaSession
    with organization_context(org):
        MpesaSession.objects.filter(pk=session.pk).update(status=MpesaSession.CLOSED)
    shut = client.post("/api/v1/accounting/investments/sold/", {"business_fund": business, "profit": 0, "idempotency_key": "invest-shut"}, format="json")
    assert shut.status_code == 400 and "Open today's M-Pesa shift first" in str(shut.json())
    with organization_context(org):
        MpesaSession.objects.filter(pk=session.pk).update(status=MpesaSession.OPEN)
    put = client.post("/api/v1/accounting/investments/sold/", {"business_fund": business, "profit": 0, "commission_from": "CASH",
                      "idempotency_key": "invest-cash"}, format="json")
    assert put.status_code == 201, put.content
    with organization_context(org):
        from apps.mpesa.services import session_balances
        assert session_balances(session) == (D("7362.00"), D("22638.00"))  # the cash left the drawer, the float keeps the commission


@pytest.mark.parametrize("source", ["CAPITAL", "BUSINESS"])
def test_money_taken_out_into_the_float_tops_it_up_and_waits_nowhere_else(kept, source):
    """2026-12-16, owner: 20,000 taken out of CIC for float was left in the till as if waiting to be invested again."""
    client, org, session, business = kept
    from apps.accounting import statements
    from apps.accounting.money_check import places
    from apps.mpesa.models import MpesaSession, MpesaTransaction
    from apps.mpesa.services import session_balances
    account = business
    if source == "CAPITAL":
        account = client.post("/api/v1/accounting/investments/", {"name": "CIC MMF", "holder": "OWN"}, format="json").json()["id"]
    move = lambda **data: client.post(f"/api/v1/accounting/investments/{account}/move/", data, format="json")
    assert move(kind="DEPOSIT", amount="50000", source="OWNER" if source == "CAPITAL" else "CAPITAL", idempotency_key="in").status_code == 201
    out = move(kind="WITHDRAWAL", amount="20000", source=source, place="AGENCY_FLOAT", speed="STANDARD", note="Float for the agency", idempotency_key="float")
    assert out.status_code == 201, out.content
    assert move(kind="WITHDRAWAL", amount="20000", source=source, place="AGENCY_FLOAT", speed="STANDARD", note="Float for the agency", idempotency_key="float").status_code == 201
    assert D(str(out.json()["value"])) == D("30000")
    with organization_context(org):
        assert session_balances(session) == (D("10000"), D("42638"))  # once, however often it is sent
        assert all(p["expected"] == 0 for p in places())
        assert statements.balances().get("1400", {"balance": 0})["balance"] == (D("30000") if source == "BUSINESS" else 0)
        top_up = MpesaTransaction.objects.get(transaction_type="FLOAT_TOPUP")
    assert client.post(f"/api/v1/mpesa/transactions/{top_up.pk}/reverse/", {"reason": "x", "idempotency_key": "r"}, format="json").status_code == 400

    taken = next(m for m in out.json()["movements"] if m["kind"] == "WITHDRAWAL")["id"]
    undo = lambda: client.post(f"/api/v1/accounting/investments/movements/{taken}/undo/", {"reason": "Wrong"}, format="json")
    with organization_context(org):
        MpesaSession.objects.filter(pk=session.pk).update(status=MpesaSession.CLOSED)
    assert undo().status_code == 400  # the shift was counted with it
    assert move(kind="WITHDRAWAL", amount="5", source=source, place="AGENCY_FLOAT", idempotency_key="shut").status_code == 400
    with organization_context(org):
        MpesaSession.objects.filter(pk=session.pk).update(status=MpesaSession.OPEN)
    assert undo().status_code == 200
    with organization_context(org):
        assert session_balances(session) == (D("10000"), D("22638"))
        assert all(p["expected"] == 0 for p in places())
        from apps.accounting.investments import value
        from apps.accounting.models import Investment
        assert value(Investment.objects.get(pk=account)) == D("50000")
