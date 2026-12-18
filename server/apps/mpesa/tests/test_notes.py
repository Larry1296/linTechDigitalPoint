"""The running count of notes and coins in the drawer: entered after each cash transaction, compared with it."""
from decimal import Decimal

import pytest

from apps.mpesa.tests.test_part_return import move
from apps.mpesa.tests.test_parts_own_money import lintech, open_shift  # noqa: F401
from apps.tenancy.context import organization_context

pytestmark = pytest.mark.django_db
D = Decimal
OPENING = {"1000": 17, "500": 1, "200": 18, "100": 17, "50": 17, "coins": "325"}  # 23,975


@pytest.fixture
def desk(lintech):  # noqa: F811
    lintech.shift = open_shift(lintech, 23975, 50000, cash_count=OPENING).json()["id"]
    return lintech


def drawer(shop, client=None):
    return (client or shop.client).get("/api/v1/mpesa/dashboard/").json()["drawer"]


def customer(shop, kind, value, key, client=None):
    made = (client or shop.client).post("/api/v1/mpesa/transactions/", {"session": shop.shift, "transaction_type": f"CUSTOMER_{kind}", "amount": str(value),
                                        "idempotency_key": key}, format="json")
    assert made.status_code == 201, made.content
    return made.json()["id"]


def notes(shop, body, client=None):
    return (client or shop.client).post(f"/api/v1/mpesa/sessions/{shop.shift}/notes/", body, format="json")


def agrees(row):
    return D(str(row["difference"])) == 0


def test_notes_follow_each_deposit_and_withdrawal(desk):
    start = drawer(desk)
    assert D(str(start["total"])) == D("23975") and agrees(start) and start["pending"] == []
    pk = customer(desk, "DEPOSIT", 500, "d1")
    waiting = drawer(desk)
    assert [(row["ids"], D(str(row["cash"]))) for row in waiting["pending"]] == [([pk], D("500"))] and agrees(waiting)
    # What was entered is not what was recorded.
    wrong = notes(desk, {"transactions": [pk], "changes": {"200": 2}})
    assert wrong.status_code == 400 and "400.00" in str(wrong.content) and "500.00" in str(wrong.content)
    # A 1,000 note in and 500 given back.
    body = {"transactions": [pk], "changes": {"1000": 1, "500": -1}}
    saved = notes(desk, body)
    assert saved.status_code == 201, saved.content
    assert saved.json()["count"] == {"1000": 18, "500": 0, "200": 18, "100": 17, "50": 17, "coins": "325.00"}
    assert notes(desk, body).status_code == 201 and D(str(drawer(desk)["total"])) == D("24475")  # sent twice, counted once
    out = customer(desk, "WITHDRAWAL", 1000, "w1")
    none_left = notes(desk, {"transactions": [out], "changes": {"500": -2}})
    assert none_left.status_code == 400 and "500 notes" in str(none_left.content)
    after = notes(desk, {"transactions": [out], "changes": {"1000": -1}}).json()
    assert after["count"]["1000"] == 17 and agrees(after) and after["pending"] == []


def test_a_short_deposit_is_tracked_and_a_count_starts_again(desk):
    pk = customer(desk, "DEPOSIT", 500, "d1")
    short = notes(desk, {"transactions": [pk], "changes": {"200": 2, "50": 1}, "accept_difference": True}).json()
    assert D(str(short["difference"])) == D("-50")
    assert [(D(str(r["entered"])), D(str(r["expected"]))) for r in short["differences"]] == [(D("450"), D("500"))]
    customer(desk, "DEPOSIT", 1000, "d2")  # never entered: the full count covers it
    counted = notes(desk, {"cash_count": {**OPENING, "1000": 18, "500": 2}}).json()
    assert counted["pending"] == [] and agrees(counted) and counted["differences"] == []
    for bad in ({"cash_count": {"1000": -1}}, {"transactions": [pk], "changes": {"1000": 1}}, {"transactions": "x", "changes": {}}):
        assert notes(desk, bad).status_code == 400


def test_reversing_and_correcting_keep_the_count_right(desk):
    url = "/api/v1/mpesa/transactions/{}/{}/"
    pk = customer(desk, "DEPOSIT", 500, "d1")
    notes(desk, {"transactions": [pk], "changes": {"500": 1}})
    fixed = desk.client.post(url.format(pk, "correct"), {"amount": "700", "reason": "typed 500", "idempotency_key": "c1"}, format="json").json()["id"]
    row = drawer(desk)
    assert D(str(row["total"])) == D("23975") and [p["ids"] for p in row["pending"]] == [[fixed]] and agrees(row)
    desk.client.post(url.format(fixed, "reverse"), {"reason": "not done", "idempotency_key": "u1"}, format="json")
    row = drawer(desk)
    assert row["pending"] == [] and agrees(row)
    # Typed wrong, the drawer counted, then corrected: the cash was already in that count.
    late = customer(desk, "DEPOSIT", 100, "d2")
    counted = notes(desk, {"cash_count": {**OPENING, "200": 19}}).json()
    assert D(str(counted["difference"])) == D("100")
    desk.client.post(url.format(late, "correct"), {"amount": "200", "reason": "it was 200", "idempotency_key": "c2"}, format="json")
    row = drawer(desk)
    assert row["pending"] == [] and agrees(row)


def test_a_float_top_up_and_its_cost_are_one(desk):
    move(desk, desk.shift, "FLOAT_TOPUP", 20000, "DRAWER", "t1", transaction_cost="50")
    (row,) = drawer(desk)["pending"]
    assert len(row["ids"]) == 2 and D(str(row["cash"])) == D("-20050") and row["type"] == "FLOAT_TOPUP"
    saved = notes(desk, {"transactions": row["ids"], "changes": {"1000": -17, "200": -15, "50": -1}}).json()
    assert agrees(saved) and D(str(saved["total"])) == D("3925") and saved["pending"] == []
    # Money from outside leaves the drawer as it was: nothing to ask.
    move(desk, desk.shift, "FLOAT_TOPUP", 5000, "OUTSIDE", "t2", transaction_cost="50")
    assert drawer(desk)["pending"] == []


def test_a_money_check_is_a_full_count_and_a_correction_moves_no_notes(desk):
    customer(desk, "DEPOSIT", 500, "d1")
    checked = desk.client.post(f"/api/v1/mpesa/sessions/{desk.shift}/money-check/", {"actual_cash": "24475", "actual_float": "49500",
                               "cash_count": {**OPENING, "500": 2}}, format="json")
    assert checked.status_code == 201, checked.content
    row = drawer(desk)
    assert row["pending"] == [] and agrees(row) and row["count"]["500"] == 2
    desk.client.post("/api/v1/mpesa/transactions/", {"session": desk.shift, "transaction_type": "ADJUSTMENT", "amount": "75", "cash_delta": "-75",
                     "float_delta": "0", "notes": "short", "idempotency_key": "a1"}, format="json")
    row = drawer(desk)
    assert row["pending"] == [] and D(str(row["difference"])) == D("75")


def test_a_shift_opened_without_notes_asks_for_one_count(lintech):  # noqa: F811
    lintech.shift = open_shift(lintech, 1000, 5000).json()["id"]
    pk = customer(lintech, "DEPOSIT", 500, "d1")
    assert drawer(lintech) == {"count": None, "pending": [], "differences": []}
    assert notes(lintech, {"transactions": [pk], "changes": {"500": 1}}).status_code == 400
    assert agrees(notes(lintech, {"cash_count": {"1000": 1, "500": 1}}).json())


def test_an_employee_enters_notes_but_never_sees_the_count(desk):
    from django.contrib.auth.models import User
    from rest_framework.test import APIClient
    from apps.tenancy.models import Membership
    worker = User.objects.create_user("worker", password="Safe-pass-1848")
    Membership.objects.create(user=worker, organization=desk.org, role="EMPLOYEE", open_pages=["mpesa"])
    client = APIClient()
    client.force_login(worker)
    move(desk, desk.shift, "FLOAT_TOPUP", 1000, "DRAWER", "t1")
    pk = customer(desk, "DEPOSIT", 500, "d1", client)
    seen = drawer(desk, client)
    assert set(seen) == {"pending"} and [row["ids"] for row in seen["pending"]] == [[pk]]
    saved = notes(desk, {"transactions": [pk], "changes": {"500": 1}}, client)
    assert saved.status_code == 201 and saved.json() == {"pending": []}
    assert notes(desk, {"cash_count": OPENING}, client).status_code == 400
    with organization_context(desk.org):
        from apps.mpesa.models import MpesaNoteCount
        assert MpesaNoteCount.objects.get().counted_by == worker


def test_many_deposits_take_one_set_of_notes(desk):
    """2026-12-18, owner: ten deposits one after the other, then only the notes they added, together."""
    amounts = [113, 114, 115, 116, 117, 118, 119, 120, 158, 160]
    ids = [customer(desk, "DEPOSIT", amount, f"d{amount}") for amount in amounts]
    body = {"transactions": ids, "changes": {"500": 1, "200": 2, "100": 2, "50": 3}}  # 1,250
    assert notes(desk, {**body, "transactions": [*ids, 999999]}).status_code == 400
    assert notes(desk, {**body, "changes": {"500": 1}}).status_code == 400
    saved = notes(desk, body).json()
    assert saved["pending"] == [] and agrees(saved) and D(str(saved["total"])) == D("25225")
    assert notes(desk, body).status_code == 201 and D(str(drawer(desk)["total"])) == D("25225")  # sent twice, counted once
    # In and out together: 300 in, 1,000 out.
    both = [customer(desk, "DEPOSIT", 300, "x1"), customer(desk, "WITHDRAWAL", 1000, "x2")]
    saved = notes(desk, {"transactions": both, "changes": {"200": 1, "100": 1, "1000": -1}}).json()
    assert saved["pending"] == [] and agrees(saved)


def test_correcting_one_of_many_asks_only_for_the_change(desk):
    url = "/api/v1/mpesa/transactions/{}/{}/"
    ids = [customer(desk, "DEPOSIT", amount, f"d{amount}") for amount in (100, 200, 500)]
    notes(desk, {"transactions": ids, "changes": {"500": 1, "200": 1, "100": 1}})
    fixed = desk.client.post(url.format(ids[0], "correct"), {"amount": "150", "reason": "it was 150", "idempotency_key": "c1"}, format="json").json()["id"]
    row = drawer(desk)
    assert [D(str(p["cash"])) for p in row["pending"]] == [D("50")] and agrees(row) and D(str(row["total"])) == D("24775")
    row = notes(desk, {"transactions": row["pending"][0]["ids"], "changes": {"50": 1}}).json()
    assert row["pending"] == [] and agrees(row)
    desk.client.post(url.format(fixed, "reverse"), {"reason": "not done", "idempotency_key": "u1"}, format="json")
    row = drawer(desk)
    assert [D(str(p["cash"])) for p in row["pending"]] == [D("-100")] and agrees(row)
    # Typed wrong but the notes entered right: correcting the record settles it, with nothing more to enter.
    more = [customer(desk, "DEPOSIT", amount, f"e{amount}") for amount in (100, 200)]
    notes(desk, {"transactions": more, "changes": {"200": 2}, "accept_difference": True})
    assert [(d["many"], D(str(d["expected"]))) for d in drawer(desk)["differences"]] == [(2, D("300"))]
    desk.client.post(url.format(more[0], "correct"), {"amount": "200", "reason": "typed 100", "idempotency_key": "c2"}, format="json")
    row = drawer(desk)
    assert len(row["pending"]) == 1 and agrees(row) and row["differences"] == []
