"""Money taken out of an investment to be spent: never "not invested yet" again, offered to whatever spends money, and
used up as it is spent (2026-12-21, owner: "i cannot withdraw from investment just to invest again")."""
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
INVEST = "/api/v1/accounting/investments/"
SPEND = "/api/v1/accounting/expenses/"


@pytest.fixture
def shop():
    owner = User.objects.create_user("taker", password="Safe-pass-1848")
    org = Organization.objects.create(name="Taking shop", slug="taking", owner=owner)
    Membership.objects.create(user=owner, organization=org, role="OWNER")
    OrganizationSubscription.objects.create(organization=org, status="ACTIVE")
    with organization_context(org):
        from apps.accounting.models import ExpenseCategory
        Store.objects.create(name="Main")
        rent = ExpenseCategory.objects.create(name="Rent")
    client = APIClient()
    client.force_login(owner)
    business = client.post(INVEST, {"name": "CIC MMF BUSINESS ACCOUNT"}, format="json").json()["id"]
    _move(client, business, "DEPOSIT", "30000", "start", source="CAPITAL", occurred_on=str(timezone.localdate() - timedelta(days=5)))
    return client, org, owner, rent, business


def _move(client, pk, kind, amount, key, source="BUSINESS", status=201, **extra):
    if kind == "WITHDRAWAL":
        extra = {"place": "MPESA", "unit": "SHOP", "speed": "STANDARD", "note": "Stock for the shop", **extra}
    answer = client.post(f"{INVEST}{pk}/move/", {"kind": kind, "amount": amount, "source": source, "idempotency_key": key, **extra}, format="json")
    assert answer.status_code == status, answer.content
    return answer.json()


def _sell(org, owner, amount, key, method="CASH", **extra):
    with organization_context(org):
        from apps.accounting.services import post
        post(unit="SHOP", method=method, amount=D(amount), kind="INCOME", reference="Sold", key=key, user=owner, cogs=D(amount) / 2, **extra)


def _cost(client, rent, amount, key, status=201, **extra):
    answer = client.post(SPEND, {"category": rent.pk, "business_unit": "SHOP", "amount": amount, "description": "Rent", "idempotency_key": key, **extra},
                         format="json")
    assert answer.status_code == status, answer.content
    return answer.json()


def _waiting(client):
    return [(row["for"], D(str(row["left"])), row["method"]) for row in client.get(f"{SPEND}to-spend/").json()]


def _page(client):
    page = client.get(INVEST).json()
    return D(str(page["not_invested_split"]["held"])), D(str(page["to_spend"])), D(str(page["business_in_places"]))


def test_money_taken_out_is_to_spend_and_never_waits_to_be_invested(shop):
    client, org, owner, rent, business = shop
    _sell(org, owner, "800", "s1")
    _move(client, business, "WITHDRAWAL", "3000", "out", note="Rent")
    assert _waiting(client) == [("Rent", D("3000"), "MPESA")]
    assert _page(client) == (D("800"), D("3000"), D("3800"))
    page = client.get(INVEST).json()
    split = page["business_money_split"]
    assert D(str(split["in_investments"]["cost"])) + D(str(split["in_investments"]["profit"])) == D("27000")
    # Investing what was sold takes the 800 only; the 3,000 stays to be spent.
    done = client.post(f"{INVEST}sold/", {"business_fund": business, "idempotency_key": "sold"}, format="json")
    assert done.status_code == 201, done.content
    assert _page(client) == (D("0"), D("3000"), D("3000"))
    assert _waiting(client) == [("Rent", D("3000"), "MPESA")]
    again = client.post(f"{INVEST}sold/", {"business_fund": business, "idempotency_key": "sold-2"}, format="json")
    assert again.status_code == 400 and "Nothing sold" in str(again.json())


def test_a_cost_paid_from_it_uses_it_up_and_cancelling_gives_it_back(shop):
    client, org, owner, rent, business = shop
    _move(client, business, "WITHDRAWAL", "2010", "tokens", note="Tokens")
    _move(client, business, "WITHDRAWAL", "1000", "rent", note="Rent")
    second = next(row for row in client.get(f"{SPEND}to-spend/").json() if row["for"] == "Rent")
    row = _cost(client, rent, "600", "c1", spends=second["id"])  # the place is the one it was taken out into, not the drawer
    assert row["paid_from"] == "money taken out of CIC MMF BUSINESS ACCOUNT, in the Lipa na M-Pesa till"
    assert _waiting(client) == [("Tokens", D("2010"), "MPESA"), ("Rent", D("400"), "MPESA")]
    assert _page(client) == (D("0"), D("2410"), D("2410"))
    assert client.post(f"{SPEND}{row['id']}/cancel/", {"reason": "Wrong"}, format="json").status_code == 200
    assert _waiting(client) == [("Tokens", D("2010"), "MPESA"), ("Rent", D("1000"), "MPESA")]
    # A bill paid later, for more than what was taken out: the rest is what was sold in the till.
    _sell(org, owner, "500", "s1", method="MPESA")
    bill = _cost(client, rent, "1200", "c2", paid=False)
    paid = client.post(f"{SPEND}{bill['id']}/pay/", {"amount": "1200", "spends": second["id"], "idempotency_key": "p"}, format="json")
    assert paid.status_code == 201 and paid.json()["status"] == "PAID", paid.content
    assert _waiting(client) == [("Tokens", D("2010"), "MPESA")]
    assert _page(client) == (D("300"), D("2010"), D("2310"))
    spent = _cost(client, rent, "50", "c3", spends=second["id"], status=400)
    assert "already spent" in str(spent)


def test_money_spent_from_its_place_without_saying_uses_it_up_too(shop):
    client, org, owner, rent, business = shop
    _move(client, business, "WITHDRAWAL", "1000", "a", note="Stock", occurred_on=str(timezone.localdate() - timedelta(days=2)))
    _cost(client, rent, "300", "c", payment_method="MPESA")
    _cost(client, rent, "100", "other-place", payment_method="CASH")
    assert _waiting(client) == [("Stock", D("700"), "MPESA")]
    with organization_context(org):
        from apps.accounting.services import post
        post(unit="SHOP", method="MPESA", amount=D("-700"), kind="TRANSFER", reference="To the M-Pesa agency", key="t", user=owner)
    assert _waiting(client) == []


def test_a_past_day_invested_leaves_what_was_taken_out_that_day(shop):
    """An earlier day's deposit is kept at noon, before that afternoon's sales; what was taken out is not touched by it."""
    client, org, owner, rent, business = shop
    day = timezone.localdate() - timedelta(days=2)
    evening = timezone.make_aware(timezone.datetime(day.year, day.month, day.day, 18))
    _move(client, business, "WITHDRAWAL", "1000", "a", note="Stock", occurred_on=str(day))
    _sell(org, owner, "500", "s", method="MPESA", occurred_at=evening)
    done = client.post(f"{INVEST}sold/", {"business_fund": business, "occurred_on": str(day), "idempotency_key": "sold"}, format="json")
    assert done.status_code == 201, done.content
    assert _waiting(client) == [("Stock", D("1000"), "MPESA")] and _page(client) == (D("0"), D("1000"), D("1000"))


def test_put_back_in_it_is_the_businesss_money_not_the_owners(shop):
    client, org, owner, rent, business = shop
    _sell(org, owner, "200", "s1")
    _move(client, business, "WITHDRAWAL", "1000", "a", note="Not bought after all")
    with organization_context(org):
        from apps.accounting import statements
        before = statements.balances()["3000"]["balance"]
    _move(client, business, "DEPOSIT", "900", "back", source="CAPITAL", with_business=True)
    assert _waiting(client) == [("Not bought after all", D("300"), "MPESA")] and _page(client) == (D("0"), D("300"), D("300"))
    _move(client, business, "DEPOSIT", "350", "rest", source="CAPITAL", with_business=True)  # 300 of it, and 50 of the owner's
    assert _waiting(client) == [] and _page(client) == (D("0"), D("0"), D("0"))
    with organization_context(org):
        assert statements.balances()["3000"]["balance"] - before == D("-50.00")
        assert statements.balances()["1400"]["balance"] == D("30250.00")


def test_a_supplier_paid_from_it(shop):
    client, org, owner, rent, business = shop
    _move(client, business, "WITHDRAWAL", "1000", "a", note="Stock")
    taken = client.get(f"{SPEND}to-spend/").json()[0]["id"]
    with organization_context(org):
        from apps.accounting.supplier_settlement import pay_supplier, receipt_balance, undo_payment
        from apps.catalog.models import Category, Product, ProductVariant
        from apps.inventory.services import complete_stock_receipt
        product = Product.objects.create(name="Cable", slug="cable", category=Category.objects.create(name="C", slug="c"))
        variant = ProductVariant.objects.create(product=product, name="Basic", sku="C-1", selling_price=100)
        receipt = complete_stock_receipt(supplier_name="Moha", external_reference="INV-1", user=owner,
                                         lines=[{"variant_id": variant.pk, "received_quantity": "10", "unit_cost": "60"}],
                                         payment={"method": "TAKEN_OUT", "spends": taken, "amount": "250"})
        pay_supplier(receipt=receipt, amount="350", source="TAKEN_OUT", spends=taken, user=owner, key="rest")
        state = receipt_balance(receipt)
        assert state["owed"] == 0 and {p["source_label"] for p in state["payments"]} == {"Money taken out of CIC MMF BUSINESS ACCOUNT"}
    assert _waiting(client) == [("Stock", D("400"), "MPESA")]
    with organization_context(org):
        undo_payment(receipt=receipt, entry_id=state["payments"][-1]["id"], reason="Wrong", user=owner)
    assert _waiting(client) == [("Stock", D("750"), "MPESA")]


def test_paying_straight_from_an_account_leaves_other_money_taken_out_alone(shop):
    client, org, owner, rent, business = shop
    _move(client, business, "WITHDRAWAL", "1000", "a", note="Stock", place="OTHER")
    _cost(client, rent, "400", "direct", payment_method="INVESTMENT", investment_id=business)
    assert _waiting(client) == [("Stock", D("1000"), "OTHER")]
    page = client.get(INVEST).json()
    movement = next(m for m in page["investments"][0]["movements"] if m["note"] == "Stock")
    assert client.post(f"{INVEST}movements/{movement['id']}/undo/", {"reason": "Wrong"}, format="json").status_code in (200, 201)
    assert _waiting(client) == []


def test_only_those_who_may_see_investments_are_shown_it(shop):
    client, org, owner, rent, business = shop
    _move(client, business, "WITHDRAWAL", "1000", "a")
    worker = User.objects.create_user("worker", password="Safe-pass-1848")
    Membership.objects.create(user=worker, organization=org, role="CUSTOM", permissions=["accounting.view_expense", "accounting.add_expense"])
    other = APIClient()
    other.force_login(worker)
    assert other.get(f"{SPEND}to-spend/").json() == []


def test_the_businesss_money_taken_out_for_the_owner_leaves_the_business(shop):
    client, org, owner, rent, business = shop
    def books():
        with organization_context(org):
            from apps.accounting import statements
            rows = statements.balances()
            return {code: rows[code]["balance"] if code in rows else D("0") for code in ("1400", "3000", "6200")}
    before = books()
    row = _move(client, business, "WITHDRAWAL", "5000", "me", source="TAKEN", speed="PHONE", note="School fees")
    assert D(str(row["shop_value"])) == D("24987")  # 5,000 and the 13 charge
    assert _waiting(client) == [] and _page(client) == (D("0"), D("0"), D("0"))  # no drawer, till or bank changed
    after = books()
    assert {k: after[k] - before[k] for k in after} == {"1400": D("-5013"), "3000": D("5000"), "6200": D("13")}
    _move(client, business, "WITHDRAWAL", "24987", "all", source="TAKEN", speed="INSTANT", status=400)  # nothing left for the charge
    _move(client, business, "DEPOSIT", "10", "in", source="TAKEN", status=400)
    movement = next(m for m in row["movements"] if m["amount"] in ("5000.00", 5000.0, "5000"))
    assert client.post(f"{INVEST}movements/{movement['id']}/undo/", {"reason": "Wrong"}, format="json").status_code in (200, 201)
    assert books() == before


def test_money_taken_out_is_no_longer_the_businesss_money(shop):
    """2026-12-22, owner: "money taken out is already taken out cannot be counted as business money"."""
    client, org, owner, rent, business = shop
    _sell(org, owner, "800", "s1")

    def figures():
        board = client.get("/api/v1/inventory/dashboard/").json()
        bridge, page = board["owner_summary"]["money_bridge"], client.get(INVEST).json()
        assert D(str(board["owner_summary"]["sold"]["total"])) + sum(D(str(line["amount"])) for line in bridge["lines"]) == D(str(bridge["money_now"]))
        assert sum(D(str(place["amount"])) for place in bridge["places"]) == D(str(bridge["in_places"]))
        with organization_context(org):
            from apps.inventory.part_books import part_money
            from apps.inventory.sold_summary import money_now
            assert money_now()["total"] == D(str(bridge["money_now"])) == D(str(bridge["money_split"]["total"]))
            part = part_money("SHOP")["amount"]
        worth = next(g for g in board["net_worth"]["groups"] if g["key"] == "money")
        return (D(str(bridge["in_places"])), D(str(bridge["money_now"])), D(str(page["business_money_to_invest"]["total"])), D(str(worth["amount"]))), part

    before, part = figures()
    assert before == (D("800"), D("30800"), D("30800"), D("800"))
    _move(client, business, "WITHDRAWAL", "3000", "out", note="Rent")
    after, part_after = figures()
    assert after == (D("800"), D("27800"), D("27800"), D("800")) and part - part_after == D("3000")
    # Recording what it was spent on changes none of them: it was already out.
    _cost(client, rent, "1200", "c", spends=client.get(f"{SPEND}to-spend/").json()[0]["id"])
    assert figures() == (after, part_after)
    # The till is still counted whole until it is recorded as spent, and says which part was taken out.
    till = next(p for p in client.get("/api/v1/accounting/money-check/").json()["places"] if p["method"] == "MPESA")
    assert (D(str(till["expected"])), D(str(till["to_spend"]))) == (D("1800"), D("1800"))
