"""Each account checked against its own balance in the fund's app (CIC shows the owner's and the business's apart): a
difference is explained and settled, never called interest unless it is, and round amounts sent are recorded as sent."""
from datetime import timedelta
from decimal import Decimal
import pytest
from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.test import APIClient
from apps.accounting.models import FundCheck, Investment, InvestmentMovement
from apps.core.models import Store
from apps.tenancy.context import organization_context
from apps.tenancy.models import Membership, Organization, OrganizationSubscription

pytestmark = pytest.mark.django_db
D = Decimal
URL = "/api/v1/accounting/investments/"


@pytest.fixture
def cic():
    """The owner's own CIC account and the business's, both empty."""
    owner = User.objects.create_user("cic-check", password="Safe-pass-1848")
    org = Organization.objects.create(name="CIC check shop", slug="cic-check", owner=owner)
    Membership.objects.create(user=owner, organization=org, role="OWNER")
    OrganizationSubscription.objects.create(organization=org, status="ACTIVE")
    with organization_context(org):
        Store.objects.create(name="Main")
    client = APIClient()
    client.force_login(owner)
    own = client.post(URL, {"name": "CIC MMF", "holder": "OWN"}, format="json").json()["id"]
    business = client.post(URL, {"name": "CIC MMF BUSINESS ACCOUNT"}, format="json").json()["id"]
    return client, org, own, business


def _put(client, pk, amount, key, **extra):
    made = client.post(f"{URL}{pk}/move/", {"kind": "DEPOSIT", "amount": amount, "idempotency_key": key, **extra}, format="json")
    assert made.status_code == 201, made.content
    return made.json()


def _sell(org, amount, key="sale"):
    from apps.accounting.services import post
    with organization_context(org):
        post(unit="SHOP", method="CASH", amount=D(amount), kind="INCOME", reference="Sold", key=key, user=None)


def _check(client, pk, balances, **extra):
    return client.post(f"{URL}{pk}/fund-check/", {"balances": {str(k): v for k, v in balances.items()}, **extra}, format="json")


WHY = "Sent a round amount and some of it to my own account on Friday"


def _settle(client, pk, balances, key="check", **extra):
    extra.setdefault("explanation", WHY)
    seen = _check(client, pk, balances, preview=True).json()
    return _check(client, pk, balances, idempotency_key=key, recorded={str(a["investment"]): str(a["recorded"]) for a in seen["accounts"]}, **extra)


def _held(org, *pks):
    from apps.accounting.investments import value
    with organization_context(org):
        return tuple(value(Investment.objects.get(pk=pk)) for pk in pks)


def _drawer(org):
    from apps.accounting.investments import held_on
    with organization_context(org):
        return held_on("CASH", None, timezone.localdate())


def _books(org):
    from apps.accounting import statements
    with organization_context(org):
        books = statements.balances()
    return {code: books[code]["balance"] if code in books else D("0") for code in ("1400", "3000", "4910", "6200")}


def test_money_in_the_other_account_is_moved_and_the_rest_goes_back_to_the_drawer(cic):
    """12 December 2026: the app had 390,014.01 and 41,877.00, CIC 391,914.01 and 38,874.00."""
    client, org, own, business = cic
    _put(client, own, "390014.01", "own")
    _sell(org, "41877")
    _put(client, business, "41877", "business", with_business=True)
    shown = {own: "391914.01", business: "38874.00"}
    seen = _check(client, own, shown, preview=True).json()
    assert not seen["agrees"] and seen["warning"] == ""
    assert [(m["from"], m["to"], D(str(m["amount"]))) for m in seen["moves"]] == [(business, own, D("1900"))]
    assert {a["investment"]: D(str(a["gap"])) for a in seen["accounts"]} == {own: D("1900"), business: D("-3003")}
    assert all(D(str(a["interest"])) == 0 for a in seen["accounts"])
    with organization_context(org):
        assert InvestmentMovement.objects.count() == 2  # a look records nothing

    unsaid = _settle(client, own, shown)
    assert unsaid.status_code == 400 and "Say what the 1,103.00 less" in str(unsaid.json())
    assert _held(org, own, business) == (D("390014.01"), D("41877.00"))  # and nothing was half done

    done = _settle(client, own, shown, answers={str(business): "CASH"})
    assert done.status_code == 201, done.content
    assert _held(org, own, business) == (D("391914.01"), D("38874.00")) and _drawer(org) == D("1103")
    books = _books(org)
    # The books hold the business's account; the 1,900 is the owner's drawing, and no profit or loss came of it.
    assert (books["1400"], books["3000"], books["4910"], books["6200"]) == (D("38874.00"), D("1900"), D("0"), D("0"))
    rows = {i["id"]: i["fund_check"] for i in client.get(URL).json()["investments"]}
    assert all(D(str(c["gap"])) == 0 and c["since"] == 0 and c["checked_at"] for c in rows.values())
    assert client.get(f"{URL}reminder/").json()["fund_checks"] == []


def test_the_rest_can_be_taken_by_the_owner_or_a_charge(cic):
    client, org, own, business = cic
    _put(client, own, "1000", "own")
    _put(client, business, "5000", "business", source="CAPITAL")
    before = _books(org)
    assert _settle(client, business, {own: "1000", business: "4600"}, key="a", answers={str(business): "TAKEN"}).status_code == 201
    books = _books(org)
    assert (books["1400"], books["3000"] - before["3000"], books["6200"]) == (D("4600"), D("400"), D("0"))
    assert _settle(client, business, {own: "900", business: "4500"}, key="b", answers={str(business): "CHARGE", str(own): "OUT"}).status_code == 201
    books = _books(org)
    assert (books["1400"], books["6200"]) == (D("4500"), D("100")) and _held(org, own, business) == (D("900"), D("4500"))
    with organization_context(org):
        fee = InvestmentMovement.objects.get(kind="FEE")
        from apps.accounting.investments import settles
        assert not settles(fee)  # the month's interest is still to come
    undone = client.post(f"{URL}movements/{fee.pk}/undo/", {"reason": "not a charge"}, format="json")
    assert undone.status_code == 200 and _books(org)["6200"] == 0
    # Undoing what settled it brings the difference back in sight.
    assert D(str(undone.json()["fund_check"]["gap"])) == D("-100")


def test_not_moved_means_each_difference_is_its_own(cic):
    client, org, own, business = cic
    _put(client, own, "1000", "own")
    _sell(org, "5000")
    _put(client, business, "5000", "business", with_business=True)
    done = _settle(client, own, {own: "1300", business: "4500"}, moved=False, answers={str(own): "MINE", str(business): "CASH"})
    assert done.status_code == 201, done.content
    assert _held(org, own, business) == (D("1300"), D("4500")) and _drawer(org) == D("500") and _books(org)["3000"] == 0


def test_more_at_the_fund_came_from_the_drawer(cic):
    client, org, own, business = cic
    _sell(org, "700")
    too_much = _settle(client, own, {own: "0", business: "900"}, answers={str(business): "SOLD"})
    assert too_much.status_code == 400 and "held only 700.00" in str(too_much.json())
    assert _settle(client, own, {own: "100", business: "400"}, answers={str(business): "SOLD", str(own): "SOLD"}).status_code == 201
    assert _held(org, own, business) == (D("100"), D("400")) and _drawer(org) == D("200")


def test_a_difference_left_for_later_stays_in_sight_until_explained(cic):
    client, org, own, business = cic
    _put(client, own, "1000", "own")
    wrong = _put(client, own, "250", "twice")["movements"][0]["id"]
    assert _settle(client, own, {own: "1000", business: "0"}, leave=True).status_code == 201
    assert _held(org, own) == (D("1250"),)
    assert [(c["id"], D(str(c["gap"])), c["fund"]) for c in client.get(f"{URL}reminder/").json()["fund_checks"]] == [(own, D("-250"), "CIC")]
    client.post(f"{URL}movements/{wrong}/undo/", {"reason": "entered twice"}, format="json")
    assert client.get(f"{URL}reminder/").json()["fund_checks"] == []


def test_both_balances_are_needed_and_nothing_may_change_between_looking_and_saving(cic):
    client, org, own, business = cic
    _put(client, own, "1000", "own")
    alone = _check(client, own, {own: "1000"}, preview=True)
    assert alone.status_code == 400 and "CIC MMF BUSINESS ACCOUNT too" in str(alone.json())
    stale = _check(client, own, {own: "900", business: "0"}, idempotency_key="k", recorded={str(own): "900", str(business): "0"}, explanation=WHY, answers={str(own): "OUT"})
    assert stale.status_code == 400 and "Check again" in str(stale.json())


def test_the_month_end_interest_goes_to_each_account_as_the_fund_shows_it(cic):
    client, org, own, business = cic
    end = timezone.localdate().replace(day=1) - timedelta(days=1)
    _put(client, own, "300000", "own", occurred_on=str(end.replace(day=1)))
    _put(client, business, "30000", "business", source="CAPITAL", occurred_on=str(end.replace(day=1)))
    shown = {own: "301700.10", business: "30170.05"}
    done = _settle(client, own, shown)
    assert done.status_code == 201, done.content
    with organization_context(org):
        rows = {m.investment_id: m for m in InvestmentMovement.objects.filter(kind="INTEREST")}
    assert {pk: (m.amount, m.occurred_on) for pk, m in rows.items()} == {own: (D("1700.10"), end), business: (D("170.05"), end)}
    assert -_books(org)["4910"] == D("170.05")  # only the business's is its profit
    # Once the month's interest is in, anything more is not interest, however it is typed in.
    again = client.post(f"{URL}{business}/statement/", {"balance": "30400", "idempotency_key": "st"}, format="json")
    assert again.status_code == 400 and "it is not interest" in str(again.json())
    less = client.post(f"{URL}{business}/statement/", {"balance": "29000", "idempotency_key": "st-2"}, format="json")
    assert less.status_code == 400 and "never reached the fund" in str(less.json())
    assert _books(org)["6200"] == 0


def test_interest_not_recorded_yet_is_asked_for_before_a_shortage_is_explained(cic):
    client, org, own, business = cic
    end = timezone.localdate().replace(day=1) - timedelta(days=1)
    _put(client, own, "300000", "own", occurred_on=str(end.replace(day=1)))
    refused = _settle(client, own, {own: "299000", business: "0"}, answers={str(own): "OUT"})
    assert refused.status_code == 400 and "is not recorded yet" in str(refused.json())


def test_an_instant_charge_does_not_stand_for_the_months_interest(cic):
    client, org, own, business = cic
    end = timezone.localdate().replace(day=1) - timedelta(days=1)
    _put(client, business, "30000", "business", source="CAPITAL", occurred_on=str(end.replace(day=1)))
    out = client.post(f"{URL}{business}/move/", {"kind": "WITHDRAWAL", "amount": "1000", "source": "BUSINESS", "place": "CASH", "speed": "INSTANT", "note": "Stock for the shop",
                      "occurred_on": str(end.replace(day=10)), "idempotency_key": "out"}, format="json")
    assert out.status_code == 201, out.content
    earned = client.post(f"{URL}{business}/statement/", {"interest": "150", "occurred_on": str(end), "idempotency_key": "st"}, format="json")
    assert earned.status_code == 201, earned.content


def test_round_money_sent_is_recorded_as_sent_and_the_rest_stays_in_the_drawer(cic):
    client, org, own, business = cic
    _sell(org, "2928")
    sold = client.post(f"{URL}sold/", {"business_fund": business, "own_fund": own, "profit": "0", "amount": "2900", "idempotency_key": "sold"}, format="json")
    assert sold.status_code == 201, sold.content
    assert _held(org, business) == (D("2900"),) and _drawer(org) == D("28")
    _sell(org, "72", key="sale-2")
    # "Add money" still asks for all of it, unless the owner says the rest was not sent.
    body = {"kind": "DEPOSIT", "amount": "60", "with_business": True, "idempotency_key": "in"}
    assert client.post(f"{URL}{own}/move/", body, format="json").status_code == 400
    assert client.post(f"{URL}{own}/move/", {**body, "rest_stays": True}, format="json").status_code == 201
    assert _held(org, own) == (D("60"),) and _drawer(org) == D("40")


def test_only_accounts_at_the_same_fund_account_are_one(cic):
    client, org, own, business = cic
    other = client.post(URL, {"name": "CIC MMF 2", "holder": "OWN", "account_number": "0002"}, format="json").json()["id"]
    with organization_context(org):
        from apps.accounting.investments import same_fund_account
        assert {a.pk for a in same_fund_account(Investment.objects.get(pk=own))} == {own, business}
        assert [a.pk for a in same_fund_account(Investment.objects.get(pk=other))] == [other]


@pytest.mark.parametrize("words", ["", "mistake", "asdf asdf asdf asdf", "xxxxx aaaaaaa bbbbbbbb ccccccc", "I don't know what happened there", "1,900 12 Dec 2026 500"])
def test_a_difference_needs_a_meaningful_explanation_even_when_left(cic, words):
    client, org, own, business = cic
    _put(client, own, "1000", "own")
    for extra in ({"answers": {str(own): "OUT"}}, {"leave": True}):
        refused = _settle(client, own, {own: "900", business: "0"}, explanation=words, **extra)
        assert refused.status_code == 400 and "Explain the difference in words" in str(refused.json())
    assert _held(org, own) == (D("1000"),)
    with organization_context(org):
        assert not FundCheck.objects.filter(checked_at__isnull=False).exists()


def test_the_explanation_is_kept_with_the_check_and_on_what_it_recorded(cic):
    client, org, own, business = cic
    _put(client, own, "1000", "own")
    assert _settle(client, own, {own: "1000", business: "0"}, key="a", explanation="").status_code == 201  # they agree: nothing to explain
    assert _settle(client, own, {own: "900", business: "0"}, key="b", answers={str(own): "OUT"}).status_code == 201
    checks = client.get(URL).json()["fund_checks"]
    assert [(c["short"], c["surprise"]) for c in checks] == [("CIC", False)]
    latest, first = checks[0]["history"]
    assert (latest["explanation"], latest["settled"], latest["surprise"], first["explanation"]) == (WHY, True, False, "")
    assert {a["investment"]: (a["shown"], a["recorded"], a["gap"]) for a in latest["accounts"]}[own] == ("900.00", "1000.00", "-100.00")
    with organization_context(org):
        assert WHY in InvestmentMovement.objects.get(kind="WITHDRAWAL").note


def test_a_surprise_check_falls_at_a_random_hidden_time_and_stays_until_it_is_done(cic):
    client, org, own, business = cic
    _put(client, own, "1000", "own")
    _settle(client, own, {own: "1000", business: "0"}, key="a")
    with organization_context(org):
        planned = FundCheck.objects.get(checked_at__isnull=True)
        at = timezone.localtime(planned.due_at)
        assert 1 <= (at.date() - timezone.localdate()).days <= 7 and 8 <= at.hour < 20 and at.weekday() != 6
    assert client.get(f"{URL}reminder/").json()["fund_checks"] == []
    assert str(planned.due_at.date()) not in str(client.get(URL).json()["fund_checks"])  # nobody is told when
    with organization_context(org):
        FundCheck.objects.filter(pk=planned.pk).update(due_at=timezone.now() - timedelta(minutes=1))
    assert {c["id"] for c in client.get(f"{URL}reminder/").json()["fund_checks"] if c["surprise"]} == {own, business}
    assert client.get(URL).json()["fund_checks"][0]["surprise"] is True
    _settle(client, own, {own: "1000", business: "0"}, key="b")
    after = client.get(URL).json()["fund_checks"][0]
    assert after["surprise"] is False and after["history"][0]["surprise"] is True
    with organization_context(org):
        assert FundCheck.objects.filter(checked_at__isnull=True).count() == 1  # the next one is planned


def test_the_charge_for_money_sent_to_the_phone_is_known_and_recorded_with_its_withdrawal(cic):
    """17 December 2026, owner: 10,000 taken out, standard, straight to the phone; CIC then had 13 less than the app."""
    client, org, own, business = cic
    _put(client, own, "1000", "own")
    _put(client, business, "43708", "business", source="CAPITAL")
    _settle(client, own, {own: "1000", business: "43708"}, key="same")
    out = client.post(f"{URL}{business}/move/", {"kind": "WITHDRAWAL", "amount": "10000", "source": "BUSINESS", "place": "OTHER", "speed": "STANDARD", "note": "Stock for the shop",
                                                 "idempotency_key": "out"}, format="json")
    assert out.status_code == 201, out.content
    shown = {own: "1000", business: "33695"}
    row = next(a for a in _check(client, own, shown, preview=True).json()["accounts"] if a["investment"] == business)
    assert D(str(row["phone"]["charge"])) == D("13") and [D(str(m["amount"])) for m in row["phone"]["sent"]] == [D("10000")]
    # Another amount is not that charge, and leaving it still needs words.
    wrong = _settle(client, own, {own: "1000", business: "33690"}, key="w", answers={str(business): "PHONE"}, explanation="")
    assert wrong.status_code == 400 and _held(org, business) == (D("33708"),)
    assert _settle(client, own, shown, key="l", leave=True, explanation="").status_code == 400
    done = _settle(client, own, shown, key="p", answers={str(business): "PHONE"}, explanation="")
    assert done.status_code == 201, done.content
    assert _held(org, own, business) == (D("1000"), D("33695")) and _books(org)["6200"] == D("13")
    with organization_context(org):
        fee = InvestmentMovement.objects.get(kind="FEE")
        assert (fee.charge_of.amount, fee.charge_of.speed, fee.amount) == (D("10000"), "PHONE", D("13"))
    # Next time it is chosen on the form, and the app and CIC agree at once.
    again = client.post(f"{URL}{business}/move/", {"kind": "WITHDRAWAL", "amount": "1000", "source": "BUSINESS", "place": "OTHER", "speed": "PHONE", "note": "Stock for the shop",
                                                   "idempotency_key": "out-2"}, format="json")
    assert again.status_code == 201 and _held(org, business) == (D("32682"),)
    assert _check(client, own, {own: "1000", business: "32682"}, preview=True).json()["agrees"]
