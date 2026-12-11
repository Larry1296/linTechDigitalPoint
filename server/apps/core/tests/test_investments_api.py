"""Investments page: money put into an MMF and taken out, whose it is, interest from the statement, corrections.
The business's money moves between its places and the investment and stays the business's; the owner's own money is
never in the books. All the interest (less fees, from the statements) is the business's profit, kept in the investment."""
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
    owner = User.objects.create_user("investor", password="Safe-pass-1848")
    cashier = User.objects.create_user("invest-till", password="Safe-pass-1848")
    org = Organization.objects.create(name="Invest shop", slug="invest", owner=owner)
    Membership.objects.create(user=owner, organization=org, role="OWNER")
    Membership.objects.create(user=cashier, organization=org, role="CASHIER")
    OrganizationSubscription.objects.create(organization=org, status="ACTIVE")
    with organization_context(org):
        store = Store.objects.create(name="Main")
    client = APIClient()
    client.force_login(owner)
    return client, org, owner, cashier, store


def _mmf(client):
    made = client.post("/api/v1/accounting/investments/", {"name": "Sanlam MMF", "account_number": "MMF-0042"}, format="json")
    assert made.status_code == 201, made.content
    return made.json()["id"]


def _move(client, mmf, kind, amount, source, key, **extra):
    return client.post(f"/api/v1/accounting/investments/{mmf}/move/", {"kind": kind, "amount": amount, "source": source,
                       "idempotency_key": key, **extra}, format="json")


def _books(org):
    with organization_context(org):
        from apps.accounting import statements
        return statements.balances(), statements.reconciliation(), statements.profit_and_loss(None, None)


def _untouched(org, earned=D("0")):
    """None of the owner's own money is in the business's books; what it earned (interest less fees) is the business's
    profit, kept in the investment as the business's money (1400). No place and no owner money changes."""
    accounts, checks, pl = _books(org)
    balance = lambda code: accounts.get(code, {"balance": D("0")})["balance"]
    assert all(balance(code) == 0 for code in ("1000", "1010", "1020", "1030", "3000"))
    assert (-balance("4910") - balance("6200"), balance("1400")) == (earned, earned)
    assert next(c for c in checks if c["key"] == "investments")["reconciled"] and pl["net_profit_before_tax"] == earned


def test_money_in_and_out_stay_out_of_the_books_and_only_the_interest_is_profit(shop):
    client, org, *_ = shop
    mmf = _mmf(client)
    week_ago = timezone.localdate() - timedelta(days=7)
    put = _move(client, mmf, "DEPOSIT", "20000", "OWNER", "in-1", occurred_on=str(week_ago), reference="sjk4abc123")
    assert put.status_code == 201, put.content
    assert D(put.json()["value"]) == D("20000") and put.json()["movements"][0]["occurred_on"] == str(week_ago)
    assert put.json()["movements"][0]["reference"] == "SJK4ABC123"
    # The same click again records nothing new.
    assert len(_move(client, mmf, "DEPOSIT", "20000", "OWNER", "in-1", occurred_on=str(week_ago)).json()["movements"]) == 1
    interest = client.post(f"/api/v1/accounting/investments/{mmf}/statement/", {"balance": "20150", "idempotency_key": "st-1"}, format="json")
    assert interest.status_code == 201, interest.content
    row = interest.json()
    assert (D(row["value"]), D(row["interest"]), row["movements"][0]["kind"]) == (D("20150"), D("150"), "INTEREST")
    assert client.post(f"/api/v1/accounting/investments/{mmf}/statement/", {"balance": "20150", "idempotency_key": "st-2"},
                       format="json").status_code == 400  # nothing changed
    too_much = _move(client, mmf, "WITHDRAWAL", "30000", "OWNER", "out-big")
    # The interest is the business's, so only the 20,000 put in is the owner's own to take out.
    assert too_much.status_code == 400 and "only holds 20,000.00 of your own money" in str(too_much.json())
    out = _move(client, mmf, "WITHDRAWAL", "5000", "OWNER", "out-1")
    assert out.status_code == 201 and D(out.json()["value"]) == D("15150")
    # Only the interest is the business's profit; no money moved through the business's places.
    _untouched(org, earned=D("150"))
    with organization_context(org):
        from apps.accounting.models import CashEntry
        assert not CashEntry.objects.exists()
    assert D(client.get("/api/v1/accounting/investments/").json()["total_value"]) == D("15150")


def test_the_till_drawer_bank_agency_and_business_money_are_never_used(shop):
    client, org, owner, _, store = shop
    from apps.mpesa.models import MpesaOutlet
    from apps.mpesa.services import open_session
    mmf = _mmf(client)
    _move(client, mmf, "DEPOSIT", "1000", "OWNER", "own")
    with organization_context(org):
        session = open_session(outlet=MpesaOutlet.objects.create(store=store, display_name="Agency"), operator=owner,
                               opening_cash="50000", opening_float="30000")
    for source in ("CASH", "MPESA", "BANK", "OTHER", "AGENCY_CASH", "AGENCY_FLOAT", "EARLIER"):
        for kind in ("DEPOSIT", "WITHDRAWAL"):
            assert _move(client, mmf, kind, "100", source, f"{source}-{kind}", session_id=session.pk).status_code == 400
    with organization_context(org):
        from apps.accounting import investments
        from rest_framework.exceptions import ValidationError
        from apps.accounting.models import Investment
        with pytest.raises(ValidationError, match="Say whose money it is"):
            investments.move(investment=Investment.objects.get(pk=mmf), user=owner, kind="DEPOSIT", amount="100", source="MPESA", key="direct")
        with pytest.raises(ValidationError, match="Choose where the business's money comes from"):
            investments.move(investment=Investment.objects.get(pk=mmf), user=owner, kind="DEPOSIT", amount="100", source="BUSINESS",
                             place="AGENCY_FLOAT", key="agency")
    # The desk cannot move agency money into an investment either.
    assert client.post("/api/v1/mpesa/transactions/", {"session": session.pk, "transaction_type": "INVESTMENT", "amount": "1",
                       "cash_delta": "-1", "float_delta": "0", "idempotency_key": "sneak"}, format="json").status_code == 400
    # Nor can money in it be marked as the business's.
    own = client.get("/api/v1/accounting/investments/").json()["investments"][0]["movements"][0]["id"]
    assert client.post(f"/api/v1/accounting/investments/movements/{own}/business/", {}, format="json").status_code == 400
    _untouched(org)


def test_the_owners_own_money_goes_in_without_touching_the_business_money(shop):
    client, org, *_ = shop
    mmf = _mmf(client)
    # Far more than the business holds (nothing): it is the owner's money from outside.
    put = _move(client, mmf, "DEPOSIT", "500000", "OWNER", "own-in")
    assert put.status_code == 201, put.content
    assert D(put.json()["value"]) == D("500000") and put.json()["movements"][0]["source"] == "OWNER"
    out = _move(client, mmf, "WITHDRAWAL", "100000", "OWNER", "own-out")
    assert out.status_code == 201 and D(out.json()["value"]) == D("400000")
    # It is not the business's money, so it never enters the books: no investment, no owner capital, no profit.
    accounts, checks, pl = _books(org)
    assert all(accounts.get(code, {"balance": D("0")})["balance"] == 0 for code in ("1000", "1010", "1020", "1400", "3000"))
    assert next(c for c in checks if c["key"] == "investments")["reconciled"] and pl["net_profit_before_tax"] == 0
    assert (D(out.json()["from_owner"]), D(out.json()["from_shop"]), D(out.json()["shop_value"])) == (D("400000"), D("0"), D("0"))
    first = next(m for m in out.json()["movements"] if m["kind"] == "WITHDRAWAL")["id"]
    assert client.post(f"/api/v1/accounting/investments/movements/{first}/undo/", {"reason": "Wrong"}, format="json").status_code == 200
    accounts, *_ = _books(org)
    assert accounts.get("1400", {"balance": D("0")})["balance"] == 0


def _legacy(org, investment, kind, amount, source, key, method=None, business=None, purchase=None, days_ago=10):
    """A record as it was kept before investment money was kept apart: money moved through a business place, with
    the business's share posted to the books."""
    from apps.accounting.ledger import paired, post_journal
    from apps.accounting.models import InvestmentMovement
    from apps.accounting.services import post
    day = timezone.localdate() - timedelta(days=days_ago)
    entry = None
    if method:
        entry = post(unit="SHOP", method=method, amount=-D(amount) if kind == "DEPOSIT" else D(amount), kind="INVESTMENT",
                     reference=f"Old {kind}", key=f"investment:{key}", journal=False)
    m = InvestmentMovement.objects.create(investment=investment, kind=kind, amount=D(amount), business_amount=business, occurred_on=day,
                                          source=source, entry=entry, purchase=purchase, idempotency_key=key)
    lines = {"DEPOSIT": paired("1400", "1020" if method == "MPESA" else "3000", D(amount)),
             "WITHDRAWAL": paired("1020" if method == "MPESA" else "1030", "1400", D(amount)),
             "INTEREST": paired("1400", "4910", D(amount))}[kind]
    post_journal(key=f"investment:{m.pk}", description=f"Old {kind}", lines=lines, date=day)
    return m


def test_records_from_before_are_kept_apart_from_the_business_once(shop):
    client, org, owner, _, store = shop
    mmf = _mmf(client)
    with organization_context(org):
        from apps.accounting.models import CashEntry, Investment, InvestmentMovement, JournalEntry
        from apps.accounting.services import link_receipt, pay_purchase, purchase_outstanding
        investment = Investment.objects.get(pk=mmf)
        _legacy(org, investment, "DEPOSIT", "30000", "EARLIER", "old-in", business=D("30000"), days_ago=20)
        _legacy(org, investment, "INTEREST", "400", "", "old-interest", business=None)
        _legacy(org, investment, "WITHDRAWAL", "5000", "MPESA", "old-till", method="MPESA", business=D("5000"))
        _legacy(org, investment, "WITHDRAWAL", "10700", "OTHER", "old-other", method="OTHER", business=D("10700"))
        # Stock paid with money taken out of the investment into the till and straight on to the supplier.
        receipt = _receive(org, owner, _stock(org, store), None, "INV-9")
        purchase = link_receipt(receipt)
        _legacy(org, investment, "WITHDRAWAL", "2000", "MPESA", "receipt:INV-9:investment", method="MPESA", business=D("2000"), purchase=purchase)
        pay_purchase(purchase=purchase, amount=D("2000"), method="MPESA", key="receipt:INV-9", user=owner, reference="INV-9")
    before = client.get("/api/v1/accounting/investments/").json()["investments"][0]
    assert D(before["value"]) == D("12700")  # 30,000 + 400 − 5,000 − 10,700 − 2,000
    money = client.get("/api/v1/accounting/money-check/").json()
    expected = {p["method"]: D(p["expected"]) for p in money["places"]}
    # The till and "other" hold only the business's own money; the supplier stays paid, with the owner's own money.
    assert expected["MPESA"] == 0 and expected.get("OTHER", D("0")) == 0
    # Their investment entries were taken back out, so nothing is kept in investments from the business's places.
    assert all(D(str(part["amount"])) == 0 for place in money["places"] for part in place["parts"] if part["key"] == "invested")
    owner_money = [s for s in money["starting"] if not s["can_undo"]]
    assert [D(s["amount"]) for s in owner_money] == [D("2000")] and "Owner's own money from Sanlam MMF" in owner_money[0]["note"]
    accounts, checks, pl = _books(org)
    # The owner's 2,000 that paid the supplier is in the books as the owner's money put in (3000), and the 400 interest
    # as profit, kept in the investment as the business's money.
    assert all(accounts.get(code, {"balance": D("0")})["balance"] == 0 for code in ("1020", "1030"))
    assert (accounts["4910"]["balance"], accounts["1400"]["balance"], accounts["3000"]["balance"], pl["net_profit_before_tax"]) == (D("-400"), D("400"), D("-2000"), D("400"))
    assert next(c for c in checks if c["key"] == "investments")["reconciled"]
    row = client.get("/api/v1/accounting/investments/").json()["investments"][0]
    assert D(row["value"]) == D("12700") and all(m["source"] in ("OWNER", "") for m in row["movements"])
    till = next(m for m in row["movements"] if D(m["amount"]) == D("5000"))
    assert "first recorded into the Lipa na M-Pesa till" in till["note"]
    with organization_context(org):
        assert purchase_outstanding(purchase) == D("18000")  # the 2,000 paid stays paid
        assert not InvestmentMovement.objects.exclude(business_amount=0).exclude(whose="BUSINESS").exists()
        counts = (CashEntry.objects.count(), JournalEntry.objects.count())
    client.get("/api/v1/accounting/money-check/")  # done once: nothing more happens
    with organization_context(org):
        assert (CashEntry.objects.count(), JournalEntry.objects.count()) == counts


def test_a_lower_statement_is_a_fee_and_mistakes_are_undone_in_order(shop):
    client, org, *_ = shop
    mmf = _mmf(client)
    deposit = _move(client, mmf, "DEPOSIT", "1000", "OWNER", "in-1").json()["movements"][0]["id"]
    fee = client.post(f"/api/v1/accounting/investments/{mmf}/statement/", {"balance": "990", "idempotency_key": "st-1"}, format="json").json()
    assert (fee["movements"][0]["kind"], D(fee["fees"]), D(fee["value"])) == ("FEE", D("10"), D("990"))
    out = _move(client, mmf, "WITHDRAWAL", "990", "OWNER", "out-1").json()["movements"][0]["id"]
    blocked = client.post(f"/api/v1/accounting/investments/movements/{deposit}/undo/", {"reason": "Wrong fund"}, format="json")
    assert blocked.status_code == 400 and "Undo that first" in str(blocked.json())
    assert client.post(f"/api/v1/accounting/investments/movements/{out}/undo/", {"reason": "Wrong fund"}, format="json").status_code == 200
    assert client.post(f"/api/v1/accounting/investments/movements/{fee['movements'][0]['id']}/undo/", {"reason": "x"}, format="json").status_code == 200
    undone = client.post(f"/api/v1/accounting/investments/movements/{deposit}/undo/", {"reason": "Wrong fund"}, format="json")
    assert undone.status_code == 200 and D(undone.json()["value"]) == D("0")
    _untouched(org)


def test_each_investment_has_a_kind_and_its_risk(shop):
    client, *_ = shop
    sacco = client.post("/api/v1/accounting/investments/", {"name": "Stima Sacco", "kind": "SACCO", "annual_rate": "11"}, format="json").json()
    assert (sacco["kind"]["label"], sacco["kind"]["risk_label"], sacco["fund"]) == ("Sacco deposits", "Low to medium", None)
    # Following a fund's published rate makes it that fund's money market fund.
    kcb = client.post("/api/v1/accounting/investments/", {"name": "KCB MMF", "kind": "EQUITY"}, format="json").json()
    assert kcb["fund"]["code"] == "KCB_MMF_KES" and kcb["kind"]["code"] == "MMF" and kcb["kind"]["risk_label"] == "Low"
    assert client.post("/api/v1/accounting/investments/", {"name": "Mystery", "kind": "CRYPTO"}, format="json").status_code == 400


def test_an_investment_recorded_by_mistake_is_removed_and_everything_in_it_undone(shop):
    client, org, owner, cashier, _ = shop
    mmf = _mmf(client)
    _move(client, mmf, "DEPOSIT", "20000", "OWNER", "in-1", occurred_on=str(timezone.localdate() - timedelta(days=3)))
    _move(client, mmf, "DEPOSIT", "5000", "OWNER", "in-own")  # more added to what is already in it
    client.post(f"/api/v1/accounting/investments/{mmf}/statement/", {"balance": "25100", "idempotency_key": "st"}, format="json")
    _move(client, mmf, "WITHDRAWAL", "3000", "OWNER", "out")
    assert D(client.get("/api/v1/accounting/investments/").json()["total_value"]) == D("22100")
    till = APIClient()
    till.force_login(cashier)
    assert till.post(f"/api/v1/accounting/investments/{mmf}/remove/", {"reason": "x"}, format="json").status_code == 403
    assert client.post(f"/api/v1/accounting/investments/{mmf}/remove/", {"reason": ""}, format="json").status_code == 400
    assert client.post(f"/api/v1/accounting/investments/{mmf}/remove/", {"reason": "Entered twice"}, format="json").status_code == 204
    listed = client.get("/api/v1/accounting/investments/").json()
    assert listed["investments"] == [] and D(listed["total_value"]) == 0
    _untouched(org)
    assert _move(client, mmf, "DEPOSIT", "100", "OWNER", "late").status_code == 400
    # The name is free again for the right account.
    assert client.post("/api/v1/accounting/investments/", {"name": "Sanlam MMF"}, format="json").status_code == 201


def test_cashiers_cannot_see_or_move_investments(shop):
    client, org, _, cashier, _ = shop
    mmf = _mmf(client)
    _move(client, mmf, "DEPOSIT", "500", "OWNER", "in-1")
    till = APIClient()
    till.force_login(cashier)
    assert till.get("/api/v1/accounting/investments/").status_code == 403
    assert _move(till, mmf, "DEPOSIT", "1", "OWNER", "in-2").status_code == 403
    assert client.post("/api/v1/accounting/investments/", {"name": "sanlam mmf"}, format="json").status_code == 400


def test_money_check_follows_only_the_businesss_money_put_into_or_taken_out_of_an_investment(shop):
    client, org, *_ = shop
    mmf = _mmf(client)
    client.post("/api/v1/accounting/money-check/starting/", {"method": "MPESA", "amount": "80000", "idempotency_key": "start"}, format="json")
    assert _move(client, mmf, "DEPOSIT", "50000", "OWNER", "sweep").status_code == 201
    assert _move(client, mmf, "WITHDRAWAL", "10000", "OWNER", "back").status_code == 201
    with organization_context(org):
        from apps.accounting.money_check import expected
        total, parts = expected("MPESA")
    assert total == D("80000") and parts["invested"] == 0  # the owner's own money: the till is untouched
    # The business's money put in empties the till: never less than it holds.
    short = _move(client, mmf, "DEPOSIT", "30000", "BUSINESS", "biz-short", place="MPESA")
    assert short.status_code == 400 and "at least 80,000.00" in str(short.json())
    assert _move(client, mmf, "DEPOSIT", "80000", "BUSINESS", "biz", place="MPESA").status_code == 201
    with organization_context(org):
        total, parts = expected("MPESA")
    assert (total, parts["invested"]) == (D("0"), D("-80000"))


def _stock(org, store):
    from apps.catalog.models import Category, Product, ProductVariant
    with organization_context(org):
        category = Category.objects.create(name="Phones", slug="phones")
        return ProductVariant.objects.create(product=Product.objects.create(name="Phone", slug="phone", category=category),
                                             name="Basic", sku="PH-1", selling_price=3000)


def _receive(org, user, variant, payment, number):
    from apps.inventory.services import complete_stock_receipt
    with organization_context(org):
        return complete_stock_receipt(supplier_name="Phone Hub", external_reference=number, user=user, payment=payment,
                                      lines=[{"variant_id": variant.pk, "received_quantity": "10", "unit_cost": "2000"}])


def test_stock_paid_from_the_mmf_is_the_owners_own_money_paying_the_supplier(shop):
    client, org, owner, _, store = shop
    mmf = _mmf(client)
    assert _move(client, mmf, "DEPOSIT", "50000", "OWNER", "sweep").status_code == 201
    receipt = _receive(org, owner, _stock(org, store), {"method": "INVESTMENT", "investment_id": mmf, "via": "MPESA", "amount": "20000"}, "INV-77")
    with organization_context(org):
        from apps.accounting.models import SupplierPurchase
        from apps.accounting.money_check import expected
        from apps.accounting.services import purchase_outstanding
        from apps.accounting.supplier_settlement import receipt_balance, undo_payment
        assert purchase_outstanding(SupplierPurchase.objects.get(receipt=receipt)) == 0
        # The till never saw it: the owner's money came in as "other" money and went straight to the supplier.
        assert expected("MPESA")[0] == 0 and expected("OTHER")[0] == 0
        payment = receipt_balance(receipt)["payments"][0]
        assert payment["source"] == "INVESTMENT"
    row = client.get("/api/v1/accounting/investments/").json()["investments"][0]
    taken = row["movements"][0]
    assert (D(row["value"]), taken["kind"], taken["source"]) == (D("30000"), "WITHDRAWAL", "OWNER")
    assert taken["purchase"]["receipt_number"] == "INV-77" and taken["purchase"]["supplier"] == "Phone Hub"
    accounts, checks, pl = _books(org)
    assert accounts.get("1400", {"balance": D("0")})["balance"] == 0 and accounts["2000"]["balance"] == D("0")
    assert next(c for c in checks if c["key"] == "investments")["reconciled"] and pl["net_profit_before_tax"] == D("0")
    # Undoing the payment puts the money back in the investment and the supplier is owed again.
    with organization_context(org):
        undo_payment(receipt=receipt, entry_id=payment["id"], reason="Wrong receipt", user=owner)
        assert purchase_outstanding(SupplierPurchase.objects.get(receipt=receipt)) == D("20000") and expected("OTHER")[0] == 0
    assert D(client.get("/api/v1/accounting/investments/").json()["total_value"]) == D("50000")


def test_stock_cannot_be_paid_from_the_mmf_beyond_its_value_or_by_a_cashier(shop):
    from rest_framework.exceptions import ValidationError
    client, org, owner, cashier, store = shop
    mmf = _mmf(client)
    _move(client, mmf, "DEPOSIT", "5000", "OWNER", "in")
    phone = _stock(org, store)
    with pytest.raises(ValidationError, match="only holds 5,000.00"):
        _receive(org, owner, phone, {"method": "INVESTMENT", "investment_id": mmf, "via": "BANK", "amount": "20000"}, "INV-1")
    with pytest.raises(ValidationError, match="not allowed to take money out of investments"):
        _receive(org, cashier, phone, {"method": "INVESTMENT", "investment_id": mmf, "via": "BANK", "amount": "1000"}, "INV-2")
    with organization_context(org):
        from apps.inventory.models import StockReceipt
        assert not StockReceipt.objects.exists()  # nothing half-recorded
    assert D(client.get("/api/v1/accounting/investments/").json()["total_value"]) == D("5000")


def _rate(org, mmf, month, rate):
    from apps.accounting.models import Investment, InvestmentRate
    with organization_context(org):
        InvestmentRate.objects.create(investment=Investment.objects.get(pk=mmf), month=month, annual_rate=D(rate), recorded_on=month)


def _estimate(org, mmf, today):
    from apps.accounting.investment_interest import estimate
    from apps.accounting.models import Investment
    with organization_context(org):
        return estimate(Investment.objects.get(pk=mmf), today=today)


def _days(org, mmf, today):
    from apps.accounting.investment_interest import day_by_day
    from apps.accounting.models import Investment
    with organization_context(org):
        return day_by_day(Investment.objects.get(pk=mmf), today=today)


def test_interest_is_estimated_daily_and_added_after_tax_at_each_month_end(shop):
    client, org, *_ = shop
    mmf = _mmf(client)
    start = (timezone.localdate().replace(day=1) - timedelta(days=70)).replace(day=1)  # the first of a month at least two months ago
    month_end = (start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    next_month = month_end + timedelta(days=1)
    assert _estimate(org, mmf, month_end) is None  # nothing invested and no rate yet
    _move(client, mmf, "DEPOSIT", "100000", "OWNER", "in", occurred_on=str(start))
    assert _estimate(org, mmf, month_end) is None  # no rate recorded: nothing to estimate from
    _rate(org, mmf, start, "12")
    _rate(org, mmf, next_month, "10")
    first = _estimate(org, mmf, month_end)
    days = (month_end - start).days
    gross = D("100000") * D("0.12") / 365 * days
    assert (first["since"], first["days"], first["rate"]) == (start, days, D("12.000"))
    # As the fund works it out: before tax, tax and after tax each rounded to the cent from the unrounded interest.
    cent = D("0.01")
    month1 = gross.quantize(cent)
    net1 = (gross * D("0.85")).quantize(cent)
    assert first["gross"] == month1 and first["tax"] == (gross * D("0.15")).quantize(cent) and first["net"] == net1
    assert first["value"] == D("100000") + first["net"]
    # Ten days into the next month: the first month's interest, after tax, now earns interest too, at the new rate.
    later = _estimate(org, mmf, next_month + timedelta(days=9))
    expected = month1 + ((D("100000") + net1) * D("0.10") / 365 * 10).quantize(cent)
    assert later["gross"] == expected and later["rate"] == D("10.000")
    # Day by day from the day the money went in, newest first: invested, what each day added and the total after it.
    rows = _days(org, mmf, next_month + timedelta(days=9))
    today, yesterday, first = rows[0], rows[1], rows[-1]
    assert (first["date"], first["invested"], first["moved"], first["interest"], first["value"]) == (start, D("100000"), D("100000"), 0, D("100000"))
    assert len(rows) == (next_month + timedelta(days=9) - start).days + 1 and today["value"] == later["value"]
    assert abs(today["interest"] - (D("100000") + gross * D("0.85")) * D("0.10") / 365 * D("0.85")) <= D("0.01")
    assert today["value"] - yesterday["value"] == today["interest"] and today["interest_so_far"] == later["net"]
    assert sum(r["interest"] for r in rows) == later["net"] and next(r for r in rows if r["date"] == month_end)["rate"] == D("12.000")
    # Money taken out stops earning from that day: the total drops by it and the interest after is on what is left.
    _move(client, mmf, "WITHDRAWAL", "40000", "OWNER", "out", occurred_on=str(next_month + timedelta(days=5)))
    after = _estimate(org, mmf, next_month + timedelta(days=9))
    rows = _days(org, mmf, next_month + timedelta(days=9))
    out_day = next(r for r in rows if r["date"] == next_month + timedelta(days=5))
    assert (out_day["moved"], out_day["invested"]) == (D("-40000"), D("60000")) and rows[0]["value"] == after["value"]
    left = D("60000") + net1
    expected = month1 + ((D("100000") + net1) * D("0.10") / 365 * 5 + left * D("0.10") / 365 * 5).quantize(cent)
    assert after["gross"] == expected and after["value"] == D("60000") + after["net"]
    # A statement: that day takes the statement's figure and the days after build on it, still ending at the estimate.
    client.post(f"/api/v1/accounting/investments/{mmf}/statement/", {"balance": "61000", "idempotency_key": "st",
                "occurred_on": str(next_month + timedelta(days=7))}, format="json")
    rows = _days(org, mmf, next_month + timedelta(days=9))
    statement = next(r for r in rows if r["date"] == next_month + timedelta(days=7))
    assert statement["statement"] and statement["value"] == D("61000") and statement["interest_so_far"] == D("1000")
    assert rows[0]["value"] == _estimate(org, mmf, next_month + timedelta(days=9))["value"] > D("61000")


def test_monthly_check_records_the_rate_and_the_statement_interest_and_reminds_until_done(shop):
    client, org, owner, cashier, _ = shop
    mmf = _mmf(client)
    other = client.post("/api/v1/accounting/investments/", {"name": "CIC MMF", "annual_rate": "13.5", "tax_rate": "15"}, format="json").json()
    assert D(str(other["current_rate"]["annual_rate"])) == D("13.5") and not other["check_due"]  # nothing in it yet
    _move(client, mmf, "DEPOSIT", "50000", "OWNER", "in")
    _move(client, other["id"], "DEPOSIT", "20000", "OWNER", "in-cic")
    reminder = client.get("/api/v1/accounting/investments/reminder/").json()
    assert [row["name"] for row in reminder["due"]] == ["Sanlam MMF"]  # CIC already has this month's rate
    listed = client.get("/api/v1/accounting/investments/").json()
    sanlam = next(i for i in listed["investments"] if i["id"] == mmf)
    assert sanlam["check_due"] and sanlam["estimate"] is None and listed["this_month"] == reminder["month"]
    checked = client.post(f"/api/v1/accounting/investments/{mmf}/monthly/", {"annual_rate": "12.8", "balance": "50410", "idempotency_key": "m-1"}, format="json")
    assert checked.status_code == 201, checked.content
    row = checked.json()
    assert not row["check_due"] and D(str(row["current_rate"]["annual_rate"])) == D("12.8") and D(str(row["current_rate"]["statement_balance"])) == D("50410")
    assert (D(row["value"]), D(row["interest"]), row["movements"][0]["kind"]) == (D("50410"), D("410"), "INTEREST")
    assert row["estimate"]["days"] == 0 and D(str(row["estimate"]["net"])) == 0  # just checked against the statement
    # The same click again changes nothing; a later correction this month replaces the rate without a second row.
    again = client.post(f"/api/v1/accounting/investments/{mmf}/monthly/", {"annual_rate": "12.8", "balance": "50410", "idempotency_key": "m-1"}, format="json").json()
    assert len([m for m in again["movements"] if m["kind"] == "INTEREST"]) == 1
    fixed = client.post(f"/api/v1/accounting/investments/{mmf}/monthly/", {"annual_rate": "12.75", "idempotency_key": "m-2"}, format="json").json()
    assert [D(str(r["annual_rate"])) for r in fixed["rates"]] == [D("12.75")] and D(str(fixed["rates"][0]["statement_balance"])) == D("50410")
    assert client.get("/api/v1/accounting/investments/reminder/").json()["due"] == []
    assert client.post(f"/api/v1/accounting/investments/{mmf}/monthly/", {"annual_rate": "130", "idempotency_key": "m-3"}, format="json").status_code == 400
    _untouched(org, earned=D("410"))  # the interest is the business's profit
    client.force_login(cashier)
    assert client.post(f"/api/v1/accounting/investments/{mmf}/monthly/", {"annual_rate": "1", "idempotency_key": "m-4"}, format="json").status_code == 403
    assert client.get("/api/v1/accounting/investments/reminder/").status_code == 403


def test_own_money_dated_earlier_earns_from_that_day_and_each_statement_keeps_the_apps_prediction(shop):
    client, org, *_ = shop
    mmf = _mmf(client)
    start = (timezone.localdate().replace(day=1) - timedelta(days=40)).replace(day=1)
    month_end = (start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    # Recorded today, but the money went in on the first of a past month, from the owner's own pocket.
    _move(client, mmf, "DEPOSIT", "100000", "OWNER", "own-earlier", occurred_on=str(start))
    _rate(org, mmf, start, "12")
    predicted = _estimate(org, mmf, month_end)
    assert predicted["since"] == start and predicted["days"] == (month_end - start).days
    row = client.post(f"/api/v1/accounting/investments/{mmf}/statement/", {"balance": "100900", "idempotency_key": "st",
                      "occurred_on": str(month_end)}, format="json").json()
    check = row["statements"][0]
    assert check["date"] == str(month_end) and check["since"] == str(start)
    assert D(str(check["predicted"])) == predicted["net"] and D(str(check["actual"])) == D("900")
    assert D(str(check["difference"])) == D("900") - predicted["net"]
    # Nothing came out of the business: the cash book has no entry for it.
    from apps.accounting.models import CashEntry
    with organization_context(org):
        assert not CashEntry.objects.exists()


def test_interest_is_in_the_dashboard_profit_on_its_statement_date_and_undo_takes_it_out(shop):
    client, org, *_ = shop
    mmf = _mmf(client)
    _move(client, mmf, "DEPOSIT", "10000", "OWNER", "in", occurred_on=str(timezone.localdate() - timedelta(days=40)))
    day = timezone.localdate().replace(day=1)
    earned = client.post(f"/api/v1/accounting/investments/{mmf}/statement/", {"balance": "10120", "occurred_on": str(day), "idempotency_key": "st"},
                         format="json").json()
    period = client.get(f"/api/v1/inventory/dashboard/?start={day}&end={timezone.localdate()}").json()["period_summary"]
    assert (D(str(period["interest"])), D(str(period["profit"])), D(str(period["revenue"]))) == (D("120"), D("120"), D("0"))
    _untouched(org, earned=D("120"))
    with organization_context(org):
        from apps.accounting.models import JournalEntry
        assert JournalEntry.objects.get(source_key=f"investment-interest:{earned['movements'][0]['id']}").posting_date == day
    lower = client.post(f"/api/v1/accounting/investments/{mmf}/statement/", {"balance": "10100", "idempotency_key": "st-2"}, format="json").json()
    _untouched(org, earned=D("100"))  # fees come out of the interest
    for movement in [m for m in lower["movements"] if m["kind"] in ("INTEREST", "FEE")]:
        assert client.post(f"/api/v1/accounting/investments/movements/{movement['id']}/undo/", {"reason": "test"}, format="json").status_code == 200
    _untouched(org)
    period = client.get(f"/api/v1/inventory/dashboard/?start={day}&end={timezone.localdate()}").json()["period_summary"]
    assert D(str(period["interest"])) == 0 and D(str(period["profit"])) == 0


def test_interest_recorded_before_it_counted_is_brought_into_profit_once(shop):
    client, org, owner, *_ = shop
    mmf = _mmf(client)
    _move(client, mmf, "DEPOSIT", "5000", "OWNER", "in")
    with organization_context(org):  # interest as it was recorded before: on the Investments page, not in the books
        from apps.accounting.models import InvestmentMovement
        InvestmentMovement.objects.create(investment_id=mmf, kind="INTEREST", amount=D("60"), business_amount=D("0"), statement_balance=D("5060"),
                                          occurred_on=timezone.localdate(), idempotency_key="old-interest", created_by=owner)
        from apps.accounting.models import JournalEntry
        assert not JournalEntry.objects.filter(source_key__startswith="investment-earned:").exists()
    client.get("/api/v1/inventory/dashboard/")
    _untouched(org, earned=D("60"))
    client.get("/api/v1/inventory/dashboard/")
    _untouched(org, earned=D("60"))


def test_the_business_money_moves_from_its_place_into_the_investment_and_stays_the_businesss(shop):
    client, org, owner, *_ = shop
    mmf = _mmf(client)
    with organization_context(org):
        from apps.accounting.services import post
        post(unit="SHOP", method="MPESA", amount=D("12000"), kind="INCOME", reference="Sales", key="sales-1", user=owner)
    money = lambda: {p["method"]: D(str(p["expected"])) for p in client.get("/api/v1/accounting/money-check/").json()["places"]}
    shop_money = lambda: D(str(client.get("/api/v1/inventory/parts/SHOP/").json()["money"]["amount"]))
    before = shop_money()
    # Whose money it is must be said, with the place for the business's.
    assert _move(client, mmf, "DEPOSIT", "100", "BUSINESS", "no-place").status_code == 400
    assert _move(client, mmf, "DEPOSIT", "10000", "BUSINESS", "biz-short", place="MPESA").status_code == 400  # less than the till holds
    put = _move(client, mmf, "DEPOSIT", "12000", "BUSINESS", "biz-in", place="MPESA")
    assert put.status_code == 201, put.content
    _move(client, mmf, "DEPOSIT", "5000", "OWNER", "own-in")
    row = client.post(f"/api/v1/accounting/investments/{mmf}/statement/", {"balance": "17300", "idempotency_key": "st"}, format="json").json()
    # The till is empty; the business's money in the investment is what it put in plus all the interest.
    assert money()["MPESA"] == D("0")
    kept = client.get("/api/v1/accounting/money-check/").json()["investments"]
    assert D(str(kept["total"])) == D("12300") and [row["name"] for row in kept["accounts"]] == ["Sanlam MMF"]
    assert (D(str(row["shop_value"])), D(str(row["owner_value"]))) == (D("12300"), D("5000"))
    listed = client.get("/api/v1/accounting/investments/").json()
    assert (D(str(listed["shop_value"])), D(str(listed["owner_value"]))) == (D("12300"), D("5000"))
    assert row["movements"][-1]["whose"] == "BUSINESS"
    accounts, _, pl = _books(org)
    assert (accounts["1400"]["balance"], pl["net_profit_before_tax"]) == (D("12300"), D("300"))
    # The shop's own money is the same: it is only kept somewhere else.
    assert shop_money() == before
    # Taking out: no more than each one holds.
    assert _move(client, mmf, "WITHDRAWAL", "6000", "OWNER", "own-too-much").status_code == 400
    assert _move(client, mmf, "WITHDRAWAL", "13000", "BUSINESS", "biz-too-much", place="CASH").status_code == 400
    back = _move(client, mmf, "WITHDRAWAL", "3000", "BUSINESS", "biz-out", place="CASH").json()
    assert money()["CASH"] == D("3000") and D(str(back["shop_value"])) == D("9300")
    # Undone: the money goes back where it was.
    biz_in = next(m for m in back["movements"] if m["kind"] == "DEPOSIT" and m["whose"] == "BUSINESS")["id"]
    blocked = client.post(f"/api/v1/accounting/investments/movements/{biz_in}/undo/", {"reason": "x"}, format="json")
    assert blocked.status_code == 400 and "Undo that first" in str(blocked.json())
    biz_out = next(m for m in back["movements"] if m["kind"] == "WITHDRAWAL")["id"]
    assert client.post(f"/api/v1/accounting/investments/movements/{biz_out}/undo/", {"reason": "Wrong"}, format="json").status_code == 200
    assert money()["CASH"] == 0


def test_stock_paid_from_the_mmf_uses_the_businesss_money_in_it_first(shop):
    client, org, owner, _, store = shop
    mmf = _mmf(client)
    with organization_context(org):
        from apps.accounting.services import post
        post(unit="SHOP", method="MPESA", amount=D("3000"), kind="INCOME", reference="Sales", key="sales", user=owner)
    _move(client, mmf, "DEPOSIT", "3000", "BUSINESS", "biz", place="MPESA")
    _move(client, mmf, "DEPOSIT", "10000", "OWNER", "own")
    with organization_context(org):
        from apps.accounting.investments import pay_supplier
        from apps.accounting.services import link_receipt, purchase_outstanding
        from apps.accounting.supplier_settlement import restocking
        receipt = _receive(org, owner, _stock(org, store), None, "INV-5")
        purchase = link_receipt(receipt)
        pay_supplier(investment_id=mmf, purchase=purchase, amount=D("5000"), key="receipt:INV-5", user=owner)
        assert purchase_outstanding(purchase) == D("15000")
        paid = restocking(timezone.localdate(), timezone.localdate())
    row = client.get("/api/v1/accounting/investments/").json()["investments"][0]
    assert (D(str(row["shop_value"])), D(str(row["owner_value"]))) == (D("0"), D("8000"))
    # The business's 3,000 is its money put back into stock; the owner's 2,000 is the owner's own.
    assert (paid["business"], paid["investment"]) == (D("3000"), D("2000"))
    money = {p["method"]: D(str(p["expected"])) for p in client.get("/api/v1/accounting/money-check/").json()["places"]}
    assert money["MPESA"] == 0 and money.get("OTHER", D("0")) == 0


def test_money_first_recorded_as_the_owners_own_is_marked_as_the_businesss_from_where_it_came(shop):
    client, org, owner, *_ = shop
    mmf = _mmf(client)
    week_ago = timezone.localdate() - timedelta(days=7)
    with organization_context(org):
        from apps.accounting.services import post
        post(unit="SHOP", method="MPESA", amount=D("20000"), kind="INCOME", reference="Sales", key="sales", user=owner,
             occurred_at=timezone.now() - timedelta(days=8))
    deposit = _move(client, mmf, "DEPOSIT", "25000", "OWNER", "old", occurred_on=str(week_ago)).json()["movements"][0]["id"]
    money = lambda: {p["method"]: D(str(p["expected"])) for p in client.get("/api/v1/accounting/money-check/").json()["places"]}
    listed = client.get("/api/v1/accounting/investments/").json()
    assert (D(str(listed["shop_value"])), D(str(listed["business_in_places"]))) == (D("0"), D("20000"))
    mark = lambda **body: client.post(f"/api/v1/accounting/investments/movements/{deposit}/business/", body, format="json")
    assert mark().status_code == 400  # where it came from must be said
    assert "held none" in str(mark(place="BANK").json())  # the bank had none of it: it stays the owner's own
    row = mark(place="MPESA").json()  # all 25,000 said, but the till held only 20,000: the rest stays the owner's own
    assert (D(str(row["shop_value"])), D(str(row["owner_value"])), D(str(row["value"]))) == (D("20000"), D("5000"), D("25000"))
    assert money()["MPESA"] == 0
    accounts, *_ = _books(org)
    assert accounts["1400"]["balance"] == D("20000")
    with organization_context(org):
        from apps.accounting.models import JournalEntry
        assert JournalEntry.objects.get(source_key=f"investment-business:{deposit}").posting_date == week_ago  # on the day it went in
    assert mark(place="MPESA").status_code == 400  # once only
    # Undone: the whole deposit comes out, and the till holds its money again.
    assert client.post(f"/api/v1/accounting/investments/movements/{deposit}/undo/", {"reason": "Wrong"}, format="json").status_code == 200
    assert money()["MPESA"] == D("20000")


def test_the_businesss_money_put_in_from_several_places_raises_the_fund_by_exactly_that_much(shop):
    """Every amount put in is a real deposit: nothing takes it back off the owner's own money, so the fund's value is
    exactly what was invested (2026-11-04: a 1,000 recorded this way once left the fund 1,000 short of the statement)."""
    client, org, owner, *_ = shop
    mmf = _mmf(client)
    with organization_context(org):
        from apps.accounting.services import post
        post(unit="SHOP", method="MPESA", amount=D("30000"), kind="INCOME", reference="Sales", key="sales", user=owner)
        post(unit="CYBER", method="CASH", amount=D("8000"), kind="INCOME", reference="Services", key="services", user=owner)
    _move(client, mmf, "DEPOSIT", "50000", "OWNER", "everything")
    listed = client.get("/api/v1/accounting/investments/").json()
    assert {row["method"]: D(str(row["expected"])) for row in listed["business_places"]} == {"MPESA": D("30000"), "CASH": D("8000")}
    sweep = lambda amounts, key="k1": client.post(f"/api/v1/accounting/investments/{mmf}/business-money/", {"amounts": amounts, "idempotency_key": key}, format="json")
    row = sweep({"MPESA": "30000", "CASH": "8000"}).json()
    # The fund goes up by the 38,000 put in, all of it the business's; the owner's own 50,000 is untouched.
    assert (D(str(row["value"])), D(str(row["shop_value"])), D(str(row["owner_value"]))) == (D("88000"), D("38000"), D("50000"))
    assert not any(m["kind"] == "WITHDRAWAL" for m in row["movements"]) and not any(m["switch"] for m in row["movements"])
    money = {p["method"]: D(str(p["expected"])) for p in client.get("/api/v1/accounting/money-check/").json()["places"]}
    assert money["MPESA"] == 0 and money["CASH"] == 0
    accounts, _, pl = _books(org)
    assert accounts["1400"]["balance"] == D("38000") and pl["net_profit_before_tax"] == 0
    assert sweep({"MPESA": "30000", "CASH": "8000"}).status_code == 201  # the same click again records nothing more
    assert D(str(client.get("/api/v1/accounting/investments/").json()["total_value"])) == D("88000")
    # Undoing one deposit takes only that one back out, to its place.
    cash = next(m for m in row["movements"] if m["kind"] == "DEPOSIT" and m["source"] == "CASH")
    back = client.post(f"/api/v1/accounting/investments/movements/{cash['id']}/undo/", {"reason": "test"}, format="json").json()
    assert (D(str(back["value"])), D(str(back["shop_value"])), D(str(back["owner_value"]))) == (D("80000"), D("30000"), D("50000"))
    money = {p["method"]: D(str(p["expected"])) for p in client.get("/api/v1/accounting/money-check/").json()["places"]}
    assert money["CASH"] == D("8000")


def test_with_a_cash_drawer_for_each_part_the_businesss_money_in_the_fund_comes_from_each_drawer(shop):
    client, org, owner, *_ = shop
    org.enabled_modules = ["inventory", "pos", "services", "reports", "expenses", "investments"]
    org.settings = {"money_mode": "SEPARATE_CASH"}
    org.save(update_fields=["enabled_modules", "settings"])
    mmf = _mmf(client)
    with organization_context(org):
        from apps.accounting.services import post
        post(unit="SHOP", method="CASH", amount=D("4471"), kind="INCOME", reference="Sales", key="shop", user=owner)
        post(unit="CYBER", method="CASH", amount=D("900"), kind="INCOME", reference="Services", key="cyber", user=owner)
        post(unit="SHOP", method="MPESA", amount=D("309"), kind="INCOME", reference="Till", key="till", user=owner)
    own = _move(client, mmf, "DEPOSIT", "10000", "OWNER", "own").json()["movements"][0]["id"]
    places = {row["key"]: D(str(row["expected"])) for row in client.get("/api/v1/accounting/investments/").json()["business_places"]}
    assert places == {"CASH-SHOP": D("4471"), "CASH-CYBER": D("900"), "MPESA": D("309")}
    row = client.post(f"/api/v1/accounting/investments/{mmf}/business-money/", {"amounts": {"CASH-SHOP": "4471", "CASH-CYBER": "900", "MPESA": "309"},
                      "idempotency_key": "drawers"}, format="json")
    assert row.status_code == 201, row.content
    assert (D(str(row.json()["shop_value"])), D(str(row.json()["owner_value"]))) == (D("5680"), D("10000"))
    assert all(D(str(row["expected"])) == 0 for row in client.get("/api/v1/accounting/investments/").json()["business_places"])
    # Marking a deposit names the drawer too.
    with organization_context(org):
        post(unit="CYBER", method="CASH", amount=D("500"), kind="INCOME", reference="More services", key="cyber-2", user=owner)
    marked = client.post(f"/api/v1/accounting/investments/movements/{own}/business/", {"place": "CASH-CYBER", "amount": "500"}, format="json")
    assert marked.status_code == 200, marked.content
    assert client.post(f"/api/v1/accounting/investments/movements/{own}/business/", {"place": "CASH", "amount": "1"}, format="json").status_code == 400


def test_a_statement_got_late_ignores_money_moved_after_its_date_or_takes_the_months_interest(shop):
    """The statement is dated the 30th but arrives days later, after money was put in and taken out: only what was held
    on its date counts, so the interest is right. Or the owner types the month's interest straight from the statement."""
    client, org, *_ = shop
    mmf = _mmf(client)
    today = timezone.localdate()
    dated = today - timedelta(days=3)
    _move(client, mmf, "DEPOSIT", "50000", "OWNER", "in", occurred_on=str(today - timedelta(days=60)))
    _move(client, mmf, "DEPOSIT", "8000", "OWNER", "in-late", occurred_on=str(today - timedelta(days=1)))
    _move(client, mmf, "WITHDRAWAL", "3000", "OWNER", "out-late", occurred_on=str(today))
    row = client.post(f"/api/v1/accounting/investments/{mmf}/statement/", {"balance": "50450", "occurred_on": str(dated),
                      "idempotency_key": "st"}, format="json")
    assert row.status_code == 201, row.content
    row = row.json()
    assert D(str(row["statements"][0]["actual"])) == D("450") and D(row["value"]) == D("55450")
    _untouched(org, earned=D("450"))

    # The same month's interest typed in a second time is refused; a month with none recorded takes it on its last day.
    again = client.post(f"/api/v1/accounting/investments/{mmf}/statement/", {"interest": "10", "occurred_on": str(dated),
                        "idempotency_key": "st-2"}, format="json")
    assert again.status_code == 400 and "already recorded" in str(again.content)
    earlier = (today.replace(day=1) - timedelta(days=1)).replace(day=1) - timedelta(days=1)  # the month before last ended
    if earlier < today - timedelta(days=60):
        return
    typed = client.post(f"/api/v1/accounting/investments/{mmf}/statement/", {"interest": "300", "occurred_on": str(earlier.replace(day=5)),
                        "idempotency_key": "st-3"}, format="json")
    assert typed.status_code == 201, typed.content
    interest = next(m for m in typed.json()["movements"] if m["kind"] == "INTEREST" and m["occurred_on"] == str(earlier))
    assert D(interest["amount"]) == D("300") and D(interest["statement_balance"]) == D("50300")
    both = client.post(f"/api/v1/accounting/investments/{mmf}/statement/", {"balance": "1", "interest": "1", "idempotency_key": "st-4"}, format="json")
    assert both.status_code == 400


def test_an_instant_withdrawal_takes_its_charge_out_of_the_fund_too_and_a_standard_one_is_free(shop):
    """CIC: standard to the bank is free; instant costs 100, which leaves the fund with it, paid from the owner's own
    money. Undoing the withdrawal undoes its charge."""
    client, org, *_ = shop
    mmf = _mmf(client)
    _move(client, mmf, "DEPOSIT", "20000", "OWNER", "in")
    row = _move(client, mmf, "WITHDRAWAL", "5000", "OWNER", "fast", speed="INSTANT").json()
    assert D(str(row["value"])) == D("14900")  # 5,000 and the 100 charge
    charge = next(m for m in row["movements"] if m["charge_of"])
    withdrawal = next(m for m in row["movements"] if m["speed"] == "INSTANT")
    assert charge["charge_of"] == withdrawal["id"] and D(str(charge["amount"])) == D("100") and charge["whose"] == "OWNER"
    row = _move(client, mmf, "WITHDRAWAL", "4000", "OWNER", "bank", speed="STANDARD").json()
    assert D(str(row["value"])) == D("10900")  # free
    row = _move(client, mmf, "WITHDRAWAL", "1000", "OWNER", "fast-2", speed="INSTANT", charge="150").json()
    assert D(str(row["value"])) == D("9750")  # a different charge when the fund changes it
    # Not enough of the owner's own money left for the charge.
    assert _move(client, mmf, "WITHDRAWAL", "9750", "OWNER", "too-much", speed="INSTANT").status_code == 400
    back = client.post(f"/api/v1/accounting/investments/movements/{withdrawal['id']}/undo/", {"reason": "Wrong"}, format="json").json()
    assert D(str(back["value"])) == D("14850")
    assert all(m["reversed_at"] for m in back["movements"] if m["charge_of"] == withdrawal["id"])


def test_more_than_the_business_held_is_the_owners_own_money_put_into_the_business(shop):
    """2026-11-29, owner: the business's account holds only the business's money. 3,000 put in while the till held
    1,000: the till's 1,000 and 2,000 of the owner's own money put into the business, all of it the business's now. The
    till stops at zero, nothing is recorded as money the app had not seen, and profit does not change."""
    client, org, owner, *_ = shop
    mmf = _mmf(client)
    with organization_context(org):
        from apps.accounting.services import post
        post(unit="SHOP", method="MPESA", amount=D("1000"), kind="INCOME", reference="Sales", key="sales", user=owner)
    put = _move(client, mmf, "DEPOSIT", "3000", "BUSINESS", "beyond", place="MPESA")
    assert put.status_code == 201, put.content
    row = put.json()
    assert (D(str(row["value"])), D(str(row["shop_value"])), D(str(row["owner_value"]))) == (D("3000"), D("3000"), D("0"))
    deposit = row["movements"][0]
    assert "2,000.00 of it is your own money put into the business" in deposit["note"]
    assert _places(client)["MPESA"] == 0 and not client.get("/api/v1/accounting/money-check/").json()["starting"]
    accounts, checks, pl = _books(org)
    assert (accounts["1400"]["balance"], accounts["3000"]["balance"], pl["net_profit_before_tax"]) == (D("3000"), D("-2000"), 0)
    assert all(c["reconciled"] for c in checks if c["key"] in {"investments", "cash"})
    # Straight from the owner's pocket: no place changes, all of it the business's.
    pocket = _move(client, mmf, "DEPOSIT", "500", "CAPITAL", "pocket")
    assert pocket.status_code == 201, pocket.content
    assert D(str(pocket.json()["shop_value"])) == D("3500") and not any(_places(client).values())
    with organization_context(org):
        from apps.accounting.investments import business_split
        assert business_split()["total"] == D("3500")
    # Undone, the till holds its 1,000 of sales again and the owner's money leaves the books.
    undone = client.post(f"/api/v1/accounting/investments/movements/{deposit['id']}/undo/", {"reason": "Mistake"}, format="json")
    assert undone.status_code == 200, undone.content
    assert _places(client)["MPESA"] == D("1000") and D(str(undone.json()["shop_value"])) == D("500")
    accounts, *_ = _books(org)
    assert (accounts["1400"]["balance"], accounts["3000"]["balance"]) == (D("500"), D("-500"))
    # Your own money is never put into your own account as the business's.
    own = client.post("/api/v1/accounting/investments/", {"name": "My own MMF", "holder": "OWN"}, format="json").json()["id"]
    assert _move(client, own, "DEPOSIT", "100", "CAPITAL", "own-cap").status_code == 400


def test_money_moves_between_the_business_and_the_owners_own_accounts_both_ways(shop):
    """2026-11-29, owner: "business money can be moved to personal or vise versa". The business's money into the owner's
    own account is the owner taking it (the business's money goes down, profit stays); the owner's own into the
    business's account is the owner putting it in. No place changes; undoing one half undoes both."""
    client, org, owner, *_ = shop
    business = _mmf(client)
    own = client.post("/api/v1/accounting/investments/", {"name": "My own MMF", "holder": "OWN"}, format="json").json()["id"]
    with organization_context(org):
        from apps.accounting.services import post
        post(unit="SHOP", method="CASH", amount=D("3000"), cogs=D("2000"), kind="INCOME", reference="Sales", key="s", user=owner)
    assert _move(client, business, "DEPOSIT", "3000", "BUSINESS", "in", place="CASH").status_code == 201
    assert _move(client, own, "DEPOSIT", "5000", "OWNER", "mine").status_code == 201
    rows = lambda: {i["id"]: i for i in client.get("/api/v1/accounting/investments/").json()["investments"]}
    taken = client.post(f"/api/v1/accounting/investments/{business}/transfer/", {"to": own, "amount": "800", "whose": "BUSINESS",
                        "idempotency_key": "take"}, format="json")
    assert taken.status_code == 201, taken.content
    assert (D(str(rows()[business]["shop_value"])), D(str(rows()[own]["owner_value"]))) == (D("2200"), D("5800"))
    accounts, checks, pl = _books(org)
    assert (accounts["1400"]["balance"], accounts["3000"]["balance"], pl["net_profit_before_tax"]) == (D("2200"), D("800"), 0)
    assert all(c["reconciled"] for c in checks if c["key"] in {"investments", "cash"})
    with organization_context(org):
        from apps.accounting.investments import business_split
        split = business_split()
    assert (split["total"], split["cost"], split["profit"]) == (D("2200"), D("2000"), D("200"))  # taken off the profit
    back = client.post(f"/api/v1/accounting/investments/{own}/transfer/", {"to": business, "amount": "1000", "whose": "OWNER",
                       "idempotency_key": "give"}, format="json")
    assert back.status_code == 201, back.content
    assert (D(str(rows()[business]["shop_value"])), D(str(rows()[own]["owner_value"]))) == (D("3200"), D("4800"))
    assert _books(org)[0]["3000"]["balance"] == D("-200")
    assert not any(_places(client).values())
    # Undoing the money taken puts it back in the business, and the books with it.
    out = next(m for m in rows()[business]["movements"] if m["transfer"] and m["kind"] == "WITHDRAWAL")
    assert client.post(f"/api/v1/accounting/investments/movements/{out['id']}/undo/", {"reason": "Mistake"}, format="json").status_code == 200
    assert (D(str(rows()[business]["shop_value"])), D(str(rows()[own]["owner_value"]))) == (D("4000"), D("4000"))
    accounts, checks, _ = _books(org)
    assert (accounts["1400"]["balance"], accounts["3000"]["balance"]) == (D("4000"), D("-1000"))
    assert all(c["reconciled"] for c in checks if c["key"] in {"investments", "cash"})


def test_rent_and_wages_are_paid_straight_from_the_businesss_account(shop):
    """2026-11-29, owner: "then i want to be able to pay rent, pay employer and so on" from the business's account. No
    place changes, the cost counts in profit, and cancelling the expense puts the money back into the account."""
    client, org, owner, *_ = shop
    business = _mmf(client)
    with organization_context(org):
        from apps.accounting.services import post
        post(unit="SHOP", method="CASH", amount=D("5000"), kind="INCOME", reference="Sales", key="s", user=owner)
        from apps.accounting.models import ExpenseCategory
        rent = ExpenseCategory.objects.create(name="Rent")
    assert _move(client, business, "DEPOSIT", "5000", "BUSINESS", "in", place="CASH").status_code == 201
    pay = lambda amount, key: client.post("/api/v1/accounting/expenses/", {"category": rent.pk, "business_unit": "SHOP", "payment_method": "INVESTMENT",
                                          "investment_id": business, "amount": amount, "description": "November rent", "idempotency_key": key}, format="json")
    assert pay("9000", "too-much").status_code == 400
    paid = pay("3000", "rent")
    assert paid.status_code == 201, paid.content
    assert paid.json()["status"] == "PAID"
    assert pay("3000", "rent").status_code == 201  # the same click again pays nothing more
    listed = client.get("/api/v1/accounting/investments/").json()["investments"][0]
    assert D(str(listed["shop_value"])) == D("2000") and not any(_places(client).values())
    accounts, checks, pl = _books(org)
    assert accounts["1400"]["balance"] == D("2000") and pl["net_profit_before_tax"] == D("-3000")  # the rent counts
    assert all(c["reconciled"] for c in checks if c["key"] in {"investments", "cash"})
    cancelled = client.post(f"/api/v1/accounting/expenses/{paid.json()['id']}/cancel/", {"reason": "Wrong"}, format="json")
    assert cancelled.status_code == 200, cancelled.content
    assert D(str(client.get("/api/v1/accounting/investments/").json()["investments"][0]["shop_value"])) == D("5000")
    assert not any(_places(client).values())
    accounts, checks, pl = _books(org)
    assert accounts["1400"]["balance"] == D("5000") and pl["net_profit_before_tax"] == 0


def test_an_instant_charge_from_the_businesss_account_is_the_businesss_cost(shop):
    client, org, owner, *_ = shop
    business = _mmf(client)
    with organization_context(org):
        from apps.accounting.services import post
        post(unit="SHOP", method="CASH", amount=D("5000"), kind="INCOME", reference="Sales", key="s", user=owner)
    assert _move(client, business, "DEPOSIT", "5000", "BUSINESS", "in", place="CASH").status_code == 201
    out = _move(client, business, "WITHDRAWAL", "1000", "BUSINESS", "out", place="CASH", speed="INSTANT")
    assert out.status_code == 201, out.content
    assert (D(str(out.json()["value"])), D(str(out.json()["shop_value"]))) == (D("3900"), D("3900"))
    accounts, checks, pl = _books(org)
    assert accounts["1400"]["balance"] == D("3900") and pl["net_profit_before_tax"] == D("-100")  # the charge is a cost
    withdrawal = next(m for m in out.json()["movements"] if m["kind"] == "WITHDRAWAL")
    assert client.post(f"/api/v1/accounting/investments/movements/{withdrawal['id']}/undo/", {"reason": "Mistake"}, format="json").status_code == 200
    accounts, _, pl = _books(org)
    assert accounts["1400"]["balance"] == D("5000") and pl["net_profit_before_tax"] == 0


def test_the_businesss_money_shows_which_part_it_came_from_and_the_shops_cost_of_goods_and_profit(shop, monkeypatch):
    """The business's money in its investments, line by line: each part's money put in (the shop's, the services',
    the M-Pesa agency's commission) and the interest earned; the shop's split at its own figures into what the goods it
    sold had cost and the gross profit on them. The lines add up to the business's money."""
    client, org, owner, *_ = shop
    org.enabled_modules = ["inventory", "pos", "services", "mpesa", "reports", "expenses", "investments"]
    org.settings = {"money_mode": "SEPARATE_CASH"}
    org.save(update_fields=["enabled_modules", "settings"])
    mmf = _mmf(client)
    with organization_context(org):
        from apps.accounting.services import post
        post(unit="SHOP", method="CASH", amount=D("10000"), cogs=D("6000"), kind="INCOME", reference="Sales", key="shop", user=owner)
        post(unit="CYBER", method="CASH", amount=D("2000"), kind="INCOME", reference="Services", key="cyber", user=owner)
        post(unit="MPESA", method="CASH", amount=D("1500"), kind="INCOME", reference="Commission", key="commission", user=owner)
    assert _move(client, mmf, "DEPOSIT", "5000", "OWNER", "own").status_code == 201
    assert client.post(f"/api/v1/accounting/investments/{mmf}/business-money/", {"amounts": {"CASH-SHOP": "10000", "CASH-CYBER": "2000",
                       "CASH-MPESA": "1500"}, "idempotency_key": "drawers"}, format="json").status_code == 201
    assert client.post(f"/api/v1/accounting/investments/{mmf}/statement/", {"balance": "18700", "idempotency_key": "st"}, format="json").status_code == 201
    # The shop sold goods for 1,000 that had cost 600: 60% of its money buys the stock again, 40% is its gross profit.
    from apps.inventory import dashboard
    monkeypatch.setattr(dashboard, "pnl_rows", lambda start, end: [{"date": start, "unit": "SHOP", "field": "revenue", "amount": D("1000")},
                                                                    {"date": start, "unit": "SHOP", "field": "cogs", "amount": D("600")}])
    listed = client.get("/api/v1/accounting/investments/").json()
    split = listed["business_breakdown"]
    assert [(p["unit"], D(str(p["amount"]))) for p in split["parts"]] == [("SHOP", D("10000")), ("CYBER", D("2000")), ("MPESA", D("1500"))]
    assert D(str(split["interest"])) == D("200")
    assert (D(str(split["shop_cost"])), D(str(split["shop_profit"])), D(str(split["shop_margin"]))) == (D("6000"), D("4000"), D("40.0"))
    assert sum(D(str(p["amount"])) for p in split["parts"]) + D(str(split["interest"])) == D(str(listed["shop_value"])) == D("13700")
    # Money taken back to a part's drawer comes off that part.
    assert _move(client, mmf, "WITHDRAWAL", "500", "BUSINESS", "back", place="CASH", unit="CYBER", speed="STANDARD").status_code == 201
    parts = {p["unit"]: D(str(p["amount"])) for p in client.get("/api/v1/accounting/investments/").json()["business_breakdown"]["parts"]}
    assert parts == {"SHOP": D("10000"), "CYBER": D("1500"), "MPESA": D("1500")}


def test_the_businesss_money_put_in_is_never_less_than_its_place_held_that_day(shop):
    """2026-11-14, owner: what was sold and not invested yet sits in the drawer; putting the business's money in empties it."""
    from datetime import timedelta
    from django.utils import timezone
    client, org, owner, *_ = shop
    mmf = _mmf(client)
    today = timezone.localdate()
    yesterday = today - timedelta(days=1)
    with organization_context(org):
        from apps.accounting.services import post
        post(unit="SHOP", method="CASH", amount=D("700"), kind="INCOME", reference="Sales", key="old-sales", user=owner,
             occurred_at=timezone.now() - timedelta(days=1))
        post(unit="SHOP", method="CASH", amount=D("300"), kind="INCOME", reference="Sales", key="new-sales", user=owner)
    money = lambda: {p["method"]: D(str(p["expected"])) for p in client.get("/api/v1/accounting/money-check/").json()["places"]}
    # Yesterday the drawer held 700: a deposit dated then needs at least that, not today's sales too.
    assert _move(client, mmf, "DEPOSIT", "600", "BUSINESS", "y-short", place="CASH", occurred_on=str(yesterday)).status_code == 400
    assert _move(client, mmf, "DEPOSIT", "700", "BUSINESS", "y-all", place="CASH", occurred_on=str(yesterday)).status_code == 201
    assert money()["CASH"] == D("300")  # only what was sold since
    # More than it holds is fine: the extra is the owner's own money, and the drawer stops at zero.
    assert _move(client, mmf, "DEPOSIT", "450", "BUSINESS", "t-more", place="CASH").status_code == 201
    assert money()["CASH"] == D("0")
    # From several places at once, each place is emptied too.
    with organization_context(org):
        post(unit="SHOP", method="MPESA", amount=D("200"), kind="INCOME", reference="Sales", key="till-sales", user=owner)
    short = client.post(f"/api/v1/accounting/investments/{mmf}/business-money/", {"amounts": {"MPESA": "150"}, "idempotency_key": "many-short"}, format="json")
    assert short.status_code == 400 and "at least 200.00" in str(short.json())
    assert client.post(f"/api/v1/accounting/investments/{mmf}/business-money/", {"amounts": {"MPESA": "200"}, "idempotency_key": "many"}, format="json").status_code in (200, 201)
    assert money()["MPESA"] == D("0")


def _places(client):
    return {p["method"]: D(str(p["expected"])) for p in client.get("/api/v1/accounting/money-check/").json()["places"]}


def _parts(org, method):
    with organization_context(org):
        from apps.accounting.money_check import by_part
        return {row["unit"]: row["amount"] for row in by_part(method) if row["amount"]}


def test_the_businesss_money_put_in_takes_everything_from_the_drawer_till_and_bank_together(shop):
    """2026-11-18, owner: "when i mean shop i mean till, bank and drawer all combined, everything is invested". Sales sat
    in the drawer while the money was sent from the till: all of it goes in, the drawer is emptied too, nothing is
    recorded as money the till had that the app had not seen, and each part's share leaves its own place."""
    client, org, owner, *_ = shop
    mmf = _mmf(client)
    with organization_context(org):
        from apps.accounting.services import post
        post(unit="SHOP", method="CASH", amount=D("2600"), kind="INCOME", reference="Sales", key="shop-cash", user=owner)
        post(unit="CYBER", method="CASH", amount=D("400"), kind="INCOME", reference="Services", key="cyber-cash", user=owner)
        post(unit="SHOP", method="BANK", amount=D("500"), kind="INCOME", reference="Sales", key="bank", user=owner)
    short = _move(client, mmf, "DEPOSIT", "3000", "BUSINESS", "short", place="MPESA")
    assert short.status_code == 400
    assert "3,500.00" in str(short.json()) and "the cash drawer 3,000.00" in str(short.json()) and "the bank 500.00" in str(short.json())
    put = _move(client, mmf, "DEPOSIT", "3500", "BUSINESS", "all", place="MPESA")
    assert put.status_code == 201, put.content
    row = put.json()
    assert (D(str(row["value"])), D(str(row["shop_value"]))) == (D("3500"), D("3500"))
    assert _places(client) == {"CASH": 0, "MPESA": 0, "BANK": 0}
    assert _parts(org, "CASH") == {} and _parts(org, "MPESA") == {}
    starting = client.get("/api/v1/accounting/money-check/").json()["starting"]
    assert not starting  # nothing was unseen: it was the drawer's and the bank's money
    accounts, checks, pl = _books(org)
    assert accounts["1400"]["balance"] == D("3500") and pl["net_profit_before_tax"] == 0
    assert all(c["reconciled"] for c in checks if c["key"] in {"investments", "cash"})
    # More than everything is still fine: the extra is the owner's own money put into the business.
    with organization_context(org):
        post(unit="SHOP", method="CASH", amount=D("100"), kind="INCOME", reference="Sales", key="later", user=owner)
    more = _move(client, mmf, "DEPOSIT", "250", "BUSINESS", "more", place="MPESA")
    assert more.status_code == 201 and (D(str(more.json()["shop_value"])), D(str(more.json()["owner_value"]))) == (D("3750"), D("0"))
    assert _places(client) == {"CASH": 0, "MPESA": 0, "BANK": 0}
    assert not client.get("/api/v1/accounting/money-check/").json()["starting"]
    # Undone, the money goes back to each place it came from.
    first = next(m for m in client.get("/api/v1/accounting/investments/").json()["investments"][0]["movements"] if D(str(m["amount"])) == D("3500"))
    undone = client.post(f"/api/v1/accounting/investments/movements/{first['id']}/undo/", {"reason": "Mistake"}, format="json")
    assert undone.status_code == 200, undone.content
    assert _places(client) == {"CASH": D("3000"), "MPESA": 0, "BANK": D("500")}
    assert _parts(org, "CASH") == {"SHOP": D("2600"), "CYBER": D("400")}
    accounts, checks, _ = _books(org)
    assert accounts["1400"]["balance"] == D("250") and all(c["reconciled"] for c in checks if c["key"] in {"investments", "cash"})


def test_several_places_at_once_must_include_every_place_holding_money(shop):
    client, org, owner, *_ = shop
    mmf = _mmf(client)
    with organization_context(org):
        from apps.accounting.services import post
        post(unit="SHOP", method="CASH", amount=D("800"), kind="INCOME", reference="Sales", key="cash", user=owner)
    sweep = lambda amounts, key: client.post(f"/api/v1/accounting/investments/{mmf}/business-money/", {"amounts": amounts, "idempotency_key": key}, format="json")
    missed = sweep({"MPESA": "800"}, "missed")
    assert missed.status_code == 400 and "the cash drawer too" in str(missed.json())
    assert sweep({"CASH": "800", "MPESA": "100"}, "both").status_code in (200, 201)
    assert _places(client) == {"CASH": 0, "MPESA": 0}


def test_money_put_in_earlier_beyond_what_the_business_held_becomes_the_owners_own(shop):
    """Before 2026-11-28 money put in beyond what the business held was recorded as business money the app had not
    seen (a starting-money entry keyed investment-cover:). extras_to_own() makes it the owner's own: every place, sales
    and profit stay as they are; the business's share of the investment goes down and the owner's goes up."""
    from io import StringIO
    from django.core.management import call_command
    client, org, owner, *_ = shop
    mmf = _mmf(client)
    with organization_context(org):
        from apps.accounting.investments import move, undo
        from apps.accounting.models import Investment, InvestmentMovement
        from apps.accounting.services import post
        investment = Investment.objects.get(pk=mmf)
        from datetime import datetime, time
        yesterday = timezone.localdate() - timedelta(days=1)
        at = lambda hour: timezone.make_aware(datetime.combine(yesterday, time(hour)))
        # Yesterday 1,000 went in while the till held 600; that evening a place-wide entry brought the till up to zero.
        post(unit="SHOP", method="MPESA", amount=D("600"), kind="INCOME", reference="Sales", key="s0", user=owner, occurred_at=at(8))
        post(unit="SHOP", method="MPESA", amount=D("400"), kind="OPENING", reference="Unseen", key="investment-cover:settle:MPESA:", user=owner,
             occurred_at=at(20))
        move(investment=investment, user=owner, kind=InvestmentMovement.DEPOSIT, amount=D("1000"), source="BUSINESS", place="MPESA", key="old-0",
             occurred_on=yesterday)
        # A later one, the old way: 1,500 put in while the till held 1,000; the 500 extra recorded as unseen till money.
        post(unit="SHOP", method="MPESA", amount=D("1000"), kind="INCOME", reference="Sales", key="s1", user=owner)
        post(unit="SHOP", method="MPESA", amount=D("500"), kind="OPENING", reference="Unseen", key="investment-cover:old-1", user=owner)
        move(investment=investment, user=owner, kind=InvestmentMovement.DEPOSIT, amount=D("1500"), source="BUSINESS", place="MPESA", key="old-1")
        post(unit="SHOP", method="MPESA", amount=D("50"), kind="INCOME", reference="Sales", key="s2", user=owner)
    before = _places(client)
    assert before["MPESA"] == D("50")
    listed = lambda: client.get("/api/v1/accounting/investments/").json()["investments"][0]
    assert (D(str(listed()["shop_value"])), D(str(listed()["owner_value"]))) == (D("2500"), D("0"))
    shown = StringIO()
    call_command("extras_to_own", business=org.pk, stdout=shown)
    assert "900.00 becomes own money" in shown.getvalue() and D(str(listed()["owner_value"])) == 0  # shown, nothing recorded
    call_command("extras_to_own", business=org.pk, apply=True, stdout=StringIO())
    assert _places(client) == before
    assert (D(str(listed()["value"])), D(str(listed()["shop_value"])), D(str(listed()["owner_value"]))) == (D("2500"), D("1600"), D("900"))
    assert sum(D(str(e["amount"])) for e in client.get("/api/v1/accounting/money-check/").json()["starting"]) == 0
    accounts, checks, pl = _books(org)
    assert accounts["1400"]["balance"] == D("1600") and pl["net_profit_before_tax"] == 0
    assert all(c["reconciled"] for c in checks if c["key"] in {"investments", "cash"})
    call_command("extras_to_own", business=org.pk, apply=True, stdout=StringIO())
    assert D(str(listed()["owner_value"])) == D("900")  # once only
    # Undoing one still puts everything back where it was.
    with organization_context(org):
        undo(movement=InvestmentMovement.objects.get(idempotency_key="old-1"), user=owner, reason="test")
    assert _places(client)["MPESA"] == D("1050")
    assert (D(str(listed()["shop_value"])), D(str(listed()["owner_value"]))) == (D("600"), D("400"))
    accounts, checks, _ = _books(org)
    assert accounts["1400"]["balance"] == D("600") and all(c["reconciled"] for c in checks if c["key"] in {"investments", "cash"})


def _own(client, name="My own MMF"):
    made = client.post("/api/v1/accounting/investments/", {"name": name, "holder": "OWN"}, format="json")
    assert made.status_code == 201 and made.json()["holder"] == "OWN", made.content
    return made.json()["id"]


def test_everything_sold_goes_into_the_business_account_cost_and_profit_alike(shop):
    """2026-12-03, owner: "when investing all business money goes to business account cost of goods and profit too, its
    me to decide whether to later transfer from business to personal accounts". The money not invested yet still shows
    its cost of goods and profit (2026-11-28). Each sale's cost stays the business's; services are all profit; running
    costs come off the profit, suppliers paid off the cost."""
    client, org, owner, *_ = shop
    business = _mmf(client)
    own = _own(client)
    with organization_context(org):
        from apps.accounting.services import post
        post(unit="SHOP", method="CASH", amount=D("1000"), cogs=D("600"), kind="INCOME", reference="Sales", key="s1", user=owner)
        post(unit="SHOP", method="MPESA", amount=D("500"), cogs=D("300"), kind="INCOME", reference="Sales", key="s2", user=owner)
        post(unit="CYBER", method="CASH", amount=D("300"), kind="INCOME", reference="Printing", key="s3", user=owner)
        post(unit="SHOP", method="CASH", amount=D("-100"), kind="EXPENSE", reference="Tea", key="e1", user=owner)
    split = client.get("/api/v1/accounting/investments/").json()["not_invested_split"]
    # Held 1,700: cost 900 (600 + 300), profit 400 + 200 + 300 − 100 running costs = 800.
    assert {k: D(str(split[k])) for k in ("held", "cost", "profit", "gross_profit", "running_costs")} == \
        {"held": D("1700"), "cost": D("900"), "profit": D("800"), "gross_profit": D("900"), "running_costs": D("100")}
    # What was sold cannot go into an own account.
    wrong = client.post("/api/v1/accounting/investments/sold/", {"business_fund": own, "idempotency_key": "w"}, format="json")
    assert wrong.status_code == 400
    # Even a request still asking for the profit to go to the owner's own account puts it all in the business's account.
    put = client.post("/api/v1/accounting/investments/sold/", {"business_fund": business, "own_fund": own, "profit": "800",
                      "idempotency_key": "sold-1"}, format="json")
    assert put.status_code == 201, put.content
    assert put.json()["own"] is None and D(str(put.json()["business"])) == D("1700")
    # The same click again records nothing new.
    assert client.post("/api/v1/accounting/investments/sold/", {"business_fund": business, "idempotency_key": "sold-1"},
                       format="json").status_code == 201
    listed = {i["id"]: i for i in client.get("/api/v1/accounting/investments/").json()["investments"]}
    assert (D(str(listed[business]["shop_value"])), D(str(listed[business]["owner_value"]))) == (D("1700"), D("0"))
    assert D(str(listed[own]["value"])) == 0
    assert _places(client) == {"CASH": 0, "MPESA": 0}
    accounts, checks, _ = _books(org)
    # Nothing was taken by the owner: all 1,700 is the business's money in the investment.
    assert accounts.get("3000", {"balance": D("0")})["balance"] == 0 and accounts["1400"]["balance"] == D("1700")
    # The owner decides later: moving some of it to their own account is taking it out of the business.
    taken = client.post(f"/api/v1/accounting/investments/{business}/transfer/", {"to": own, "amount": "500", "whose": "BUSINESS",
                        "idempotency_key": "later"}, format="json")
    assert taken.status_code == 201, taken.content
    listed = {i["id"]: i for i in client.get("/api/v1/accounting/investments/").json()["investments"]}
    assert D(str(listed[business]["shop_value"])) == D("1200") and D(str(listed[own]["value"])) == D("500")
    # Nothing waiting: nothing to invest.
    empty = client.post("/api/v1/accounting/investments/sold/", {"business_fund": business, "idempotency_key": "none"}, format="json")
    assert empty.status_code == 400 and "Nothing sold" in str(empty.json())


def test_interest_in_your_own_account_is_yours_and_an_account_with_business_money_cannot_become_yours(shop):
    client, org, owner, *_ = shop
    business = _mmf(client)
    own = _own(client)
    assert _move(client, own, "DEPOSIT", "10000", "OWNER", "mine").status_code == 201
    assert client.post(f"/api/v1/accounting/investments/{own}/statement/", {"balance": "10100", "idempotency_key": "st"}, format="json").status_code == 201
    row = next(i for i in client.get("/api/v1/accounting/investments/").json()["investments"] if i["id"] == own)
    assert (D(str(row["owner_value"])), D(str(row["shop_value"]))) == (D("10100"), D("0"))
    _untouched(org)  # not the business's profit
    with organization_context(org):
        from apps.accounting.services import post
        post(unit="SHOP", method="CASH", amount=D("500"), kind="INCOME", reference="Sales", key="s", user=owner)
    assert _move(client, business, "DEPOSIT", "500", "BUSINESS", "biz", place="CASH").status_code == 201
    refused = client.post(f"/api/v1/accounting/investments/{business}/holder/", {"holder": "OWN"}, format="json")
    assert refused.status_code == 400 and "business's money" in str(refused.json())
    assert client.post(f"/api/v1/accounting/investments/{own}/holder/", {"holder": "BUSINESS"}, format="json").json()["holder"] == "BUSINESS"


def test_the_businesss_money_splits_into_cost_of_goods_and_profit_with_its_interest(shop):
    """2026-11-28, owner: the business's money card shows what was profit and what was cost of goods. Money moved into
    an investment is the same money; its interest is profit; it all adds up to the money in places and investments."""
    client, org, owner, *_ = shop
    business = _mmf(client)
    with organization_context(org):
        from apps.accounting.services import post
        post(unit="SHOP", method="CASH", amount=D("1000"), cogs=D("600"), kind="INCOME", reference="Sales", key="s1", user=owner)
    assert _move(client, business, "DEPOSIT", "1000", "BUSINESS", "in", place="CASH").status_code == 201
    assert client.post(f"/api/v1/accounting/investments/{business}/statement/", {"balance": "1050", "idempotency_key": "st"}, format="json").status_code == 201
    with organization_context(org):
        post(unit="CYBER", method="CASH", amount=D("200"), kind="INCOME", reference="Printing", key="s2", user=owner)
    whole = client.get("/api/v1/accounting/investments/").json()["business_money_split"]
    assert (D(str(whole["cost"])), D(str(whole["profit"])), D(str(whole["interest"]))) == (D("600"), D("650"), D("50"))
    assert D(str(whole["total"])) == D("1250")  # 1,050 in the fund + 200 in the drawer
    kept = whole["in_investments"]
    assert (D(str(kept["cost"])), D(str(kept["profit"]))) == (D("600"), D("450"))


def test_the_businesss_money_moves_to_its_own_account_and_the_old_one_becomes_yours(shop):
    """2026-11-28, owner: business and own money were in one CIC account; the business now has its own account."""
    client, org, owner, *_ = shop
    mixed = _mmf(client)
    made = client.post("/api/v1/accounting/investments/", {"name": "CIC MMF BUSINESS ACCOUNT"}, format="json")
    business = made.json()["id"]
    with organization_context(org):
        from apps.accounting.services import post
        post(unit="SHOP", method="CASH", amount=D("3000"), cogs=D("2000"), kind="INCOME", reference="Sales", key="s", user=owner)
    assert _move(client, mixed, "DEPOSIT", "3000", "BUSINESS", "biz", place="CASH").status_code == 201
    assert _move(client, mixed, "DEPOSIT", "10000", "OWNER", "mine").status_code == 201
    assert client.post(f"/api/v1/accounting/investments/{mixed}/statement/", {"balance": "13100", "idempotency_key": "st"}, format="json").status_code == 201
    before = _books(org)[0]["1400"]["balance"]
    too_much = client.post(f"/api/v1/accounting/investments/{mixed}/transfer/", {"to": business, "amount": "3200", "whose": "BUSINESS",
                           "idempotency_key": "big"}, format="json")
    assert too_much.status_code == 400
    moved = client.post(f"/api/v1/accounting/investments/{mixed}/transfer/", {"to": business, "amount": "3100", "whose": "BUSINESS",
                        "make_own": True, "idempotency_key": "t1"}, format="json")
    assert moved.status_code == 201, moved.content
    rows = {i["id"]: i for i in client.get("/api/v1/accounting/investments/").json()["investments"]}
    assert (D(str(rows[mixed]["value"])), D(str(rows[mixed]["shop_value"])), rows[mixed]["holder"]) == (D("10000"), D("0"), "OWN")
    assert (D(str(rows[business]["value"])), D(str(rows[business]["shop_value"]))) == (D("3100"), D("3100"))
    assert _books(org)[0]["1400"]["balance"] == before  # still the business's money in investments
    assert not any(_places(client).values())  # no place was touched
    with organization_context(org):
        from apps.accounting.investments import business_split
        assert business_split()["total"] == D("3100")  # its interest went with it, though earned in the old account
    # Undoing either half undoes both.
    came = next(m for m in rows[business]["movements"] if m["transfer"])
    client.post(f"/api/v1/accounting/investments/{mixed}/holder/", {"holder": "BUSINESS"}, format="json")
    assert client.post(f"/api/v1/accounting/investments/movements/{came['id']}/undo/", {"reason": "Mistake"}, format="json").status_code == 200
    rows = {i["id"]: i for i in client.get("/api/v1/accounting/investments/").json()["investments"]}
    assert (D(str(rows[mixed]["shop_value"])), D(str(rows[business]["value"]))) == (D("3100"), D("0"))


def test_each_parts_money_shows_even_when_one_deposit_took_all_of_it(shop):
    """2026-11-29, owner: the M-Pesa and M-KOPA commission never showed in where the business's money came from. One
    deposit sent from the till takes every part's money; each part still shows its own."""
    client, org, owner, *_ = shop
    org.enabled_modules = ["inventory", "pos", "services", "mpesa", "mkopa", "reports", "expenses", "investments"]
    org.save(update_fields=["enabled_modules"])
    mmf = _mmf(client)
    with organization_context(org):
        from apps.accounting.services import post
        post(unit="SHOP", method="CASH", amount=D("5000"), kind="INCOME", reference="Sales", key="shop", user=owner)
        post(unit="MPESA", method="BANK", amount=D("1848"), kind="INCOME", reference="Commission", key="mpesa", user=owner)
        post(unit="MKOPA", method="MPESA", amount=D("1500"), kind="INCOME", reference="M-KOPA", key="mkopa", user=owner)
    assert _move(client, mmf, "DEPOSIT", "8348", "BUSINESS", "all", place="MPESA").status_code == 201
    with organization_context(org):
        post(unit="CYBER", method="CASH", amount=D("200"), kind="INCOME", reference="Services", key="cyber", user=owner)
    parts = {p["unit"]: (p["label"], D(str(p["amount"]))) for p in client.get("/api/v1/accounting/investments/").json()["business_breakdown"]["parts"]}
    assert parts == {"SHOP": ("Shop sales", D("5000")), "MPESA": ("M-Pesa commission", D("1848")), "MKOPA": ("M-KOPA commission", D("1500"))}
    # Money put in from the owner's pocket shows as its own line.
    assert _move(client, mmf, "DEPOSIT", "700", "CAPITAL", "pocket").status_code == 201
    parts = {p["unit"]: D(str(p["amount"])) for p in client.get("/api/v1/accounting/investments/").json()["business_breakdown"]["parts"]}
    assert parts["OWNER"] == D("700") and sum(parts.values()) == D("9048")


def test_money_put_in_says_whether_the_businesss_money_is_in_it_whichever_account(shop):
    """2026-12-09, owner: 1,100 went into their own account while the drawer held 540 not invested yet, and the 540 was
    in the 1,100. Putting money in now says whether the business's money is in the amount, for every account: into the
    owner's own account the owner takes it out of the places (profit unchanged), into the business's account it is the
    business's money; the rest is the owner's own either way. Undoing puts the places back."""
    client, org, owner, *_ = shop
    business = _mmf(client)
    own = _own(client)
    with organization_context(org):
        from apps.accounting.services import post
        post(unit="SHOP", method="CASH", amount=D("540"), cogs=D("300"), kind="INCOME", reference="Sales", key="s1", user=owner)
    profit = _books(org)[2]["net_profit_before_tax"]
    # Less than what the places hold cannot include all of it.
    short = _move(client, own, "DEPOSIT", "500", "OWNER", "short", with_business=True)
    assert short.status_code == 400 and "at least 540.00" in str(short.json())
    put = _move(client, own, "DEPOSIT", "1100", "OWNER", "mine", with_business=True)
    assert put.status_code == 201, put.content
    assert (D(str(put.json()["value"])), D(str(put.json()["shop_value"]))) == (D("1100"), D("0"))
    assert "540.00 of it was the business's money" in put.json()["movements"][0]["note"]
    assert _places(client)["CASH"] == 0
    accounts, checks, pl = _books(org)
    # The owner took the 540: not a cost, so the profit is unchanged; nothing of the business's is in investments.
    assert accounts["3000"]["balance"] == D("540") and accounts.get("1400", {"balance": D("0")})["balance"] == 0
    assert pl["net_profit_before_tax"] == profit and all(c["reconciled"] for c in checks if c["key"] in {"investments", "cash"})
    # Undone: the 540 is back in the drawer.
    with organization_context(org):
        from apps.accounting.investments import undo
        from apps.accounting.models import InvestmentMovement
        undo(movement=InvestmentMovement.objects.get(idempotency_key="mine"), user=owner, reason="test")
    assert _places(client)["CASH"] == D("540")
    assert _books(org)[0].get("3000", {"balance": D("0")})["balance"] == 0
    # Into the business's account it is the business's money, wherever it sits; the rest is the owner's put into the business.
    put = _move(client, business, "DEPOSIT", "1100", "OWNER", "biz", with_business=True)
    assert put.status_code == 201, put.content
    assert (D(str(put.json()["value"])), D(str(put.json()["shop_value"]))) == (D("1100"), D("1100"))
    assert _places(client)["CASH"] == 0
    accounts, *_ = _books(org)
    assert accounts["1400"]["balance"] == D("1100") and accounts["3000"]["balance"] == D("-560")
    # Nothing waiting: with the business's money ticked it is all the owner's own put into the business.
    again = _move(client, business, "DEPOSIT", "200", "OWNER", "biz-2", with_business=True)
    assert again.status_code == 201 and D(str(again.json()["shop_value"])) == D("1300")


def test_own_money_taken_out_into_the_business_lands_in_the_chosen_place_and_undo_takes_it_back(shop):
    """2026-12-11, owner: a cost bigger than the money in hand is paid by taking money out of an investment first; your
    own money taken out into the business lands in the drawer, till or bank as your own money put into the business."""
    client, org, *_ = shop
    mmf = _mmf(client)
    assert _move(client, mmf, "DEPOSIT", "50000", "OWNER", "own-in").status_code == 201
    assert _move(client, mmf, "WITHDRAWAL", "1000", "CAPITAL", "own-to-nowhere", speed="STANDARD").status_code == 400
    out = _move(client, mmf, "WITHDRAWAL", "8000", "CAPITAL", "own-to-drawer", place="CASH", speed="STANDARD")
    assert out.status_code == 201, out.content
    assert D(out.json()["value"]) == D("42000") and D(out.json()["owner_value"]) == D("42000")
    with organization_context(org):
        from apps.accounting.money_check import expected
        assert expected("CASH")[0] == D("8000")
    accounts, checks, pl = _books(org)
    balance = lambda code: accounts.get(code, {"balance": D("0")})["balance"]
    # In the drawer as the owner's money put into the business; nothing in investments, no profit.
    assert (balance("1000"), balance("3000"), balance("1400"), pl["net_profit_before_tax"]) == (D("8000"), D("-8000"), D("0"), D("0"))
    taken = next(m for m in out.json()["movements"] if m["kind"] == "WITHDRAWAL")["id"]
    assert client.post(f"/api/v1/accounting/investments/movements/{taken}/undo/", {"reason": "Wrong"}, format="json").status_code == 200
    with organization_context(org):
        assert expected("CASH")[0] == D("0")
    accounts, *_ = _books(org)
    assert all(accounts.get(code, {"balance": D("0")})["balance"] == 0 for code in ("1000", "3000", "1400"))
