"""Buying float costs something on top of it, e.g. 50 or 100: it leaves the same source and is a cost of the agency."""
from decimal import Decimal

import pytest

from apps.accounting import statements
from apps.accounting.models import Expense
from apps.mpesa.tests.test_part_return import move, owed
from apps.mpesa.tests.test_parts_own_money import lintech, open_shift, sell  # noqa: F401
from apps.tenancy.context import organization_context

pytestmark = pytest.mark.django_db
D = Decimal


def money(shop):
    board = shop.client.get("/api/v1/mpesa/dashboard/").json()
    return D(str(board["cash"])), D(str(board["float"]))


def agency_profit(shop):
    with organization_context(shop.org):
        return sum((e.amount for e in Expense.objects.all() if e.business_unit == "MPESA"), D("0")), {k: v["balance"] for k, v in statements.balances().items()}


def drawer(shop):
    from apps.accounting.money_check import expected
    with organization_context(shop.org):
        return expected("CASH")[0]


def listed(shop, pk):
    return next(t for t in shop.client.get("/api/v1/mpesa/transactions/").json() if t["id"] == pk)


def test_the_drawer_pays_the_float_and_its_cost(lintech):
    shop = lintech
    shift = open_shift(shop, 23975, 8772).json()["id"]
    before = agency_profit(shop)[1]
    made = move(shop, shift, "FLOAT_TOPUP", 20000, "DRAWER", "t1", transaction_cost="50")
    assert made.status_code == 201, made.content
    assert money(shop) == (D("3925.00"), D("28772.00"))
    spent, after = agency_profit(shop)
    assert spent == D("50.00")
    assert after["2150"] == 0 and after["1300"] - before.get("1300", 0) == D("-20050.00") and after["1310"] - before.get("1310", 0) == D("20000.00")
    assert D(str(listed(shop, made.json()["id"])["transaction_cost"])) == D("50.00")
    # Sent twice, it counts once.
    assert move(shop, shift, "FLOAT_TOPUP", 20000, "DRAWER", "t1", transaction_cost="50").status_code == 200
    assert money(shop) == (D("3925.00"), D("28772.00"))
    part = shop.client.get("/api/v1/inventory/parts/MPESA/").json()["all_time"]
    assert (part["expenses"], part["profit"]) == (50, -50)
    # Closing with what is really there leaves no difference.
    closed = shop.client.post(f"/api/v1/mpesa/sessions/{shift}/reconcile/", {"actual_cash": "3925", "actual_float": "28772"}, format="json").json()
    assert (D(closed["cash_variance"]), D(closed["float_variance"])) == (0, 0)


def test_correcting_the_cost_and_reversing_the_top_up(lintech):
    shop = lintech
    shift = open_shift(shop, 30000, 0).json()["id"]
    before = {code: value for code, value in agency_profit(shop)[1].items() if value}
    pk = move(shop, shift, "FLOAT_TOPUP", 20000, "DRAWER", "t1", transaction_cost="50").json()["id"]
    url = "/api/v1/mpesa/transactions/{}/{}/"
    fixed = shop.client.post(url.format(pk, "correct"), {"amount": "20000", "transaction_cost": "100", "reason": "It was 100", "idempotency_key": "c1"}, format="json")
    assert fixed.status_code == 201, fixed.content
    assert money(shop) == (D("9900.00"), D("20000.00"))
    # Correcting something else keeps the cost.
    again = shop.client.post(url.format(fixed.json()["id"], "correct"), {"amount": "19000", "reason": "It was 19,000", "idempotency_key": "c2"}, format="json")
    assert money(shop) == (D("10900.00"), D("19000.00"))
    undone = shop.client.post(url.format(again.json()["id"], "reverse"), {"reason": "Not done", "idempotency_key": "u1"}, format="json")
    assert undone.status_code == 201, undone.content
    assert money(shop) == (D("30000.00"), D("0.00"))
    assert {code: value for code, value in agency_profit(shop)[1].items() if value} == before  # the books are as they were


def test_the_shops_money_is_owed_the_float_and_its_cost(lintech):
    shop = lintech
    sell(shop, 3000)
    shift = open_shift(shop, 1000, 500).json()["id"]
    short = move(shop, shift, "FLOAT_TOPUP", 2980, "SHOP:CASH", "t0", transaction_cost="50")
    assert short.status_code == 400 and "3,030.00 with the transaction cost" in str(short.content)
    made = move(shop, shift, "FLOAT_TOPUP", 2000, "SHOP:CASH", "t1", transaction_cost="50")
    assert made.status_code == 201, made.content
    assert money(shop) == (D("1000.00"), D("2500.00")) and owed(shop) == {"SHOP": D("2050.00")} and drawer(shop) == D("950.00")
    brought = next(t for t in shop.client.get("/api/v1/mpesa/transactions/").json() if t["transaction_type"] == "CASH_REBALANCE")
    alone = shop.client.post(f"/api/v1/mpesa/transactions/{brought['id']}/reverse/", {"reason": "x", "idempotency_key": "u0"}, format="json")
    assert alone.status_code == 400 and "float top-up" in str(alone.content)
    undone = shop.client.post(f"/api/v1/mpesa/transactions/{made.json()['id']}/reverse/", {"reason": "Wrong", "idempotency_key": "u1"}, format="json")
    assert undone.status_code == 201, undone.content
    assert money(shop) == (D("1000.00"), D("500.00")) and owed(shop) == {} and drawer(shop) == D("3000.00")


def test_money_from_outside_and_costs_that_cannot_be(lintech):
    shop = lintech
    shift = open_shift(shop, 1000, 500).json()["id"]
    assert move(shop, shift, "FLOAT_TOPUP", 5000, "OUTSIDE", "t1", transaction_cost="100").status_code == 201
    assert money(shop) == (D("1000.00"), D("5500.00")) and agency_profit(shop)[0] == D("100.00")
    short = move(shop, shift, "FLOAT_TOPUP", 1000, "DRAWER", "t2", transaction_cost="50")
    assert short.status_code == 400 and "transaction cost" in str(short.content)
    for bad in ("-5", "abc", "NaN"):
        assert move(shop, shift, "FLOAT_TOPUP", 100, "DRAWER", f"b{bad}", transaction_cost=bad).status_code == 400
    assert money(shop) == (D("1000.00"), D("5500.00"))  # nothing half recorded
    assert move(shop, shift, "FLOAT_TOPUP", 1000, "DRAWER", "t3", transaction_cost="").status_code == 201  # free
    assert money(shop) == (D("0.00"), D("6500.00"))
