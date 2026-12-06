"""One month's profit, record by record: every item sold with its price, cost and profit, every service, each commission
payment, the interest, each running cost, all adding up to the month's profit on the profit card."""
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
D = lambda value: Decimal(str(value))


def test_a_months_profit_is_listed_item_by_item_and_adds_up_to_the_profit_card():
    from apps.catalog.models import Category, Product, ProductVariant
    from apps.inventory.services import complete_stock_receipt
    owner = User.objects.create_user("breakdown-owner", password="Safe-pass-1848")
    org = Organization.objects.create(name="Breakdown shop", slug="breakdown", owner=owner,
                                      enabled_modules=["inventory", "pos", "services", "mpesa", "investments", "reports", "expenses"])
    Membership.objects.create(user=owner, organization=org, role="OWNER")
    OrganizationSubscription.objects.create(organization=org, status="ACTIVE")
    client = APIClient()
    client.force_login(owner)
    today = timezone.localdate()
    with organization_context(org):
        from apps.accounting.investments import move, open_investment, record_statement
        from apps.accounting.models import ExpenseCategory
        from apps.cyber.services import create_service
        from apps.mpesa.models import MpesaOutlet
        from apps.mpesa.services import open_session
        store = Store.objects.create(name="Main")
        category = Category.objects.create(name="Chargers", slug="chargers")
        charger = ProductVariant.objects.create(product=Product.objects.create(name="Charger", slug="charger", category=category),
                                                name="Standard", sku="CHG-B", selling_price=300, minimum_price=250)
        complete_stock_receipt(supplier_name="Supplier", external_reference="INV-B", received_at=timezone.now() - timedelta(hours=1),
                               lines=[{"variant_id": charger.pk, "received_quantity": "10", "unit_cost": "160"}], user=owner)
        charging = create_service(owner, "Phone charging", "10")
        outlet = MpesaOutlet.objects.create(store=store, display_name="Agent till")
        open_session(outlet=outlet, operator=owner, opening_cash="5000", opening_float="20000")
        fund = open_investment(user=owner, name="CIC MMF")
        move(investment=fund, user=owner, kind="DEPOSIT", amount="1000", source="OWNER", key="dep")
        record_statement(investment=fund, user=owner, balance="1250", key="stmt")
        rent = ExpenseCategory.objects.create(name="Rent")
    assert client.post("/api/v1/commerce/pos/complete/", {"items": [{"variant_id": charger.pk, "quantity": 2}]}, format="json").status_code == 201
    assert client.post("/api/v1/commerce/pos/complete/", {"items": [{"variant_id": charger.pk, "quantity": 1}]}, format="json").status_code == 201
    assert client.post(f"/api/v1/cyber/income/{charging.variant.product_id}/", {"option_id": charging.pk, "quantity": "2",
                       "payment_method": "CASH", "idempotency_key": "c1"}, format="json").status_code == 201
    assert client.post("/api/v1/mpesa/commission/", {"outlet": outlet.pk, "period": str(today.replace(day=1)), "amount": "700", "reference": "BRK01",
                       "settlement_method": "MPESA", "idempotency_key": "BRK01"}, format="json").status_code == 201
    assert client.post("/api/v1/accounting/expenses/", {"category": rent.pk, "business_unit": "SHOP", "amount": "100",
                       "description": "Stall rent", "idempotency_key": "r1"}, format="json").status_code == 201

    summary = client.get("/api/v1/inventory/dashboard/").json()["owner_summary"]
    answer = client.get(f"/api/v1/inventory/dashboard/month/?month={today:%Y-%m}")
    assert answer.status_code == 200
    month = answer.json()
    sections = {section["key"]: section for section in month["sections"]}
    # The charger: 3 sold at 300 each, bought at 160 each, 420 profit, with each of the two sales under it.
    goods = sections["goods"]["items"]
    assert [(item["name"], D(item["quantity"]), D(item["sold_for"]), D(item["cost"]), D(item["profit"])) for item in goods] == [
        ("Charger", D("3"), D("900"), D("480"), D("420"))]
    assert [(D(sale["quantity"]), D(sale["price"]), D(sale["profit"])) for sale in goods[0]["sales"]] == [
        (D("2"), D("300"), D("280")), (D("1"), D("300"), D("140"))]
    service = sections["services"]["items"][0]
    assert (D(service["quantity"]), D(service["sold_for"]), D(service["profit"])) == (D("2"), D("20"), D("20"))
    assert [D(line["amount"]) for line in sections["commission"]["lines"]] == [D("700")]
    assert [(line["about"], D(line["amount"])) for line in sections["interest"]["lines"]] == [
        ("Interest earned on CIC MMF, kept in it as the business's money", D("250"))]
    assert [(line["about"], D(line["amount"])) for line in sections["expenses"]["lines"]] == [("Rent: Stall rent", D("-100"))]
    # 420 + 20 + 700 + 250 − 100 = 1,290: the same as this month on the profit card.
    assert D(month["profit"]) == D("1290") == D(summary["this_month"]["profit"])
    assert sum(D(section["total"]) for section in month["sections"]) == D(month["profit"]) and month["adds_up"] is True
    assert client.get("/api/v1/inventory/dashboard/month/?month=nope").status_code == 400
