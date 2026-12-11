"""Receiving by scanning the barcode: the item's details filled in with what is missing listed, suggestions for a new
item from the shop's closest products, and one save for details, barcode, shelf and delivery."""
from decimal import Decimal

import pytest
from django.contrib.auth.models import User
from rest_framework.test import APIClient

from apps.catalog.models import Brand, Category, Product, ProductVariant
from apps.inventory.models import StockReceipt, Shelf, ShelfLevel, ShelfStack, ShelfStackCategory, StockBalance, VariantPreferredLocation, Zone

D = Decimal


@pytest.fixture(autouse=True)
def branch(db):
    from apps.core.models import Store
    return Store.objects.create(name="Main shop")


@pytest.fixture
def client():
    owner = User.objects.create_superuser("scan-owner", "scan@example.test", "Strong-pass-1296")
    api = APIClient()
    api.force_authenticate(owner)
    return api


@pytest.fixture
def shop(branch):
    zone = Zone.objects.create(store=branch, code="A", name="Zone A")
    rack = ShelfStack.objects.create(zone=zone, code="A-R1", display_name="Accessories rack", x=0, y=0, width=1, height=1, depth=1, number_of_levels=1)
    level = ShelfLevel.objects.create(stack=rack, level_number=1, y_position=0, height=1)
    root = Category.objects.create(name="Mobile Accessories", slug="mobile-accessories")
    chargers = Category.objects.create(name="Chargers", slug="chargers", parent=root)
    cables = Category.objects.create(name="Cables", slug="cables", parent=root)
    ShelfStackCategory.objects.create(stack=rack, category=root, is_primary=True)
    shelf = Shelf.objects.create(zone=zone, level=level, code="A-C1", physical_label="C1", display_name="Chargers box", x=0, y=0, width=1, height=1)
    Shelf.objects.create(zone=zone, level=level, code="A-C2", physical_label="C2", display_name="Cables box", x=0, y=0, width=1, height=1)
    oraimo = Brand.objects.create(name="Oraimo")
    full = Product.objects.create(name="Normal Full Charger", slug="normal-full-charger", category=chargers)
    full_v = ProductVariant.objects.create(product=full, name="Standard", sku="NFC", selling_price=D("450"), minimum_price=D("400"),
                                           minimum_stock=D("3"), target_stock=D("10"))
    VariantPreferredLocation.objects.create(variant=full_v, shelf=shelf)
    cable = Product.objects.create(name="Type-C cable", slug="type-c-cable", category=cables, brand=oraimo)
    cable_v = ProductVariant.objects.create(product=cable, name="1m", sku="TCC-1M", barcode="6974415130015", selling_price=D("300"))
    return {"chargers": chargers, "cables": cables, "shelf": shelf, "oraimo": oraimo, "full": full_v, "cable": cable_v}


def test_a_known_barcode_gives_the_items_details_and_what_is_missing(client, shop):
    found = client.get("/api/v1/inventory/scan/?barcode=6974415130015").json()["found"]
    assert (found["variant_id"], found["name"], found["variant_name"], found["brand"], found["category"]) == (
        shop["cable"].pk, "Type-C cable", "1m", "Oraimo", "Cables")
    assert D(found["selling_price"]) == D("300")
    assert found["missing"] == ["minimum_price", "minimum_stock", "target_stock", "shelf", "image"]


def test_a_new_barcode_gets_its_category_brand_shelf_and_prices_from_the_closest_products(client, shop):
    body = client.get("/api/v1/inventory/scan/?barcode=6941059612345&name=Oraimo 20W fast charger").json()
    assert body["found"] is None
    s = body["suggestion"]
    assert (s["category_id"], s["brand"], s["shelf"]["display_name"]) == (shop["chargers"].pk, "Oraimo", "Chargers box")
    assert (D(s["selling_price"]), D(s["minimum_stock"]), D(s["target_stock"])) == (D("450"), D("3"), D("10"))
    assert s["like"] == "Normal Full Charger" and s["sku"]
    assert body["similar"][0]["name"] == "Normal Full Charger"
    # A misspelt name still finds them.
    assert client.get("/api/v1/inventory/scan/?barcode=1&name=chargr").json()["suggestion"]["category_id"] == shop["chargers"].pk


def test_receiving_a_new_scanned_item_creates_it_with_its_barcode_and_shelf_and_adds_the_stock(client, shop):
    sent = client.post("/api/v1/inventory/scan/receive/", {
        "barcode": "6941059612345", "name": "Oraimo 20W fast charger", "category_id": shop["chargers"].pk, "brand_id": shop["oraimo"].pk,
        "selling_price": "1200", "minimum_price": "1000", "minimum_stock": "2", "target_stock": "6", "shelf_id": shop["shelf"].pk,
        "quantity": "5", "unit_cost": "800", "receipt": {"supplier_name": "Oraimo Kenya", "document_status": "NO_DOCUMENT"},
        "idempotency_key": "scan-1"}, format="json")
    assert sent.status_code == 201, sent.content
    variant = ProductVariant.objects.get(barcode="6941059612345")
    assert (variant.product.name, variant.product.category, variant.product.brand, variant.selling_price) == (
        "Oraimo 20W fast charger", shop["chargers"], shop["oraimo"], D("1200"))
    assert VariantPreferredLocation.objects.get(variant=variant).shelf == shop["shelf"]
    assert StockBalance.objects.filter(lot__variant=variant, shelf=shop["shelf"]).get().quantity == D("5")
    # Sent twice (a double tap): recorded once.
    again = client.post("/api/v1/inventory/scan/receive/", {"barcode": "6941059612345", "name": "x", "category_id": shop["chargers"].pk,
                        "selling_price": "1", "quantity": "5", "unit_cost": "800", "idempotency_key": "scan-1"}, format="json")
    assert again.status_code == 201 and ProductVariant.objects.filter(barcode="6941059612345").count() == 1


def test_receiving_an_existing_item_saves_its_corrected_details_and_links_the_barcode_scanned(client, shop):
    sent = client.post("/api/v1/inventory/scan/receive/", {
        "barcode": "6161101234567", "variant_id": shop["full"].pk, "name": "Normal Full Charger", "variant_name": "Standard",
        "category_id": shop["chargers"].pk, "brand_name": "Generic", "selling_price": "500", "minimum_price": "420", "minimum_stock": "3",
        "target_stock": "12", "shelf_id": shop["shelf"].pk, "quantity": "4", "unit_cost": "250",
        "receipt": {"supplier_name": "Luthuli", "document_status": "NO_DOCUMENT"}, "idempotency_key": "scan-2"}, format="json")
    assert sent.status_code == 201, sent.content
    shop["full"].refresh_from_db()
    assert (shop["full"].barcode, shop["full"].selling_price, shop["full"].target_stock, shop["full"].product.brand.name) == (
        "6161101234567", D("500"), D("12"), "Generic")
    assert StockBalance.objects.filter(lot__variant=shop["full"]).get().quantity == D("4")
    assert ProductVariant.objects.count() == 2


def test_a_barcode_that_belongs_to_another_item_is_refused(client, shop):
    sent = client.post("/api/v1/inventory/scan/receive/", {
        "barcode": "6974415130015", "variant_id": shop["full"].pk, "name": "Normal Full Charger", "category_id": shop["chargers"].pk,
        "selling_price": "450", "quantity": "1", "unit_cost": "250", "receipt": {"document_status": "NO_DOCUMENT"}}, format="json")
    assert sent.status_code == 400 and "already belongs to Type-C cable" in str(sent.json())
    assert StockBalance.objects.count() == 0


def test_a_upc_a_read_finds_the_ean_13_saved_and_the_other_way_round(client, shop):
    from apps.catalog.barcodes import same_codes
    assert same_codes(" 012345678905 ") == {"012345678905", "0012345678905"}
    assert same_codes("0012345678905") == {"0012345678905", "012345678905"}
    assert same_codes("6161101234567") == {"6161101234567"}
    ProductVariant.objects.filter(pk=shop["full"].pk).update(barcode="0012345678905")
    assert client.get("/api/v1/inventory/scan/?barcode=012345678905").json()["found"]["variant_id"] == shop["full"].pk
    ProductVariant.objects.filter(pk=shop["full"].pk).update(barcode="012345678905")
    assert client.get("/api/v1/inventory/scan/?barcode=0012345678905").json()["found"]["variant_id"] == shop["full"].pk
    # The other form of a code already in use is refused for a different item.
    refused = client.post("/api/v1/inventory/scan/receive/", {"barcode": "0012345678905", "name": "Copy", "category_id": shop["chargers"].pk,
                          "selling_price": "10", "quantity": "1", "unit_cost": "5", "receipt": {"document_status": "NO_DOCUMENT"}}, format="json")
    assert refused.status_code == 400 and "already belongs to Normal Full Charger" in str(refused.json())


def test_one_business_never_finds_or_changes_another_businesss_item_by_its_barcode():
    from apps.assistant.tests.test_business_assistant import make_business
    from apps.tenancy.context import organization_context
    first, second = make_business("Alpha", "ALP-1"), make_business("Beta", "BET-1")
    with organization_context(first.org):
        ProductVariant.objects.filter(pk=first.charger.pk).update(barcode="6161101234567")
    assert first.client.get("/api/v1/inventory/scan/?barcode=6161101234567").json()["found"]["variant_id"] == first.charger.pk
    assert second.client.get("/api/v1/inventory/scan/?barcode=6161101234567").json()["found"] is None
    # The same maker's barcode may be on the second business's own item too: unique per business, not everywhere.
    with organization_context(second.org):
        ProductVariant.objects.filter(pk=second.charger.pk).update(barcode="6161101234567")
    assert second.client.get("/api/v1/inventory/scan/?barcode=6161101234567").json()["found"]["variant_id"] == second.charger.pk
    # Naming the first business's item from the second one changes nothing.
    sent = second.client.post("/api/v1/inventory/scan/receive/", {"barcode": "6009876543210", "variant_id": first.charger.pk, "name": "Taken",
                              "category_id": 1, "selling_price": "1", "quantity": "1", "unit_cost": "1"}, format="json")
    assert sent.status_code == 400
    with organization_context(first.org):
        first.charger.refresh_from_db()
        assert (first.charger.barcode, first.charger.product.name) == ("6161101234567", "Alpha charger")


def test_someone_who_only_sells_sees_the_item_without_its_buying_price(client, shop):
    from apps.tenancy.permissions import has_business_permission  # noqa: F401
    from unittest import mock
    allowed = {"commerce.add_sale"}
    with mock.patch("apps.inventory.scan_receive.has_business_permission", lambda user, perm: perm in allowed):
        body = client.get("/api/v1/inventory/scan/?barcode=6974415130015&name=x").json()
    assert body["found"]["name"] == "Type-C cable" and "unit_cost" not in body["found"] and "supplier_name" not in body["found"]
    assert body["suggestion"] is None and "habit" not in body


def test_details_only_saves_the_item_and_its_barcode_without_a_delivery(client, shop):
    before = StockReceipt.objects.count()
    saved = client.post("/api/v1/inventory/scan/receive/", {"barcode": "6009876543219", "name": "Oraimo power bank", "category_id": shop["chargers"].pk,
                        "selling_price": "1500", "details_only": True}, format="json")
    assert saved.status_code == 201, saved.content
    assert saved.json()["receipt_id"] is None
    assert StockReceipt.objects.count() == before
    assert ProductVariant.objects.get(pk=saved.json()["variant_id"]).barcode == "6009876543219"
