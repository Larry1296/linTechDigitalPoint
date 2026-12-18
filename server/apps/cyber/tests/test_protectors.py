"""Screen protectors: finding what fits a phone, the JSON import, and who may see or change what."""
import json
from decimal import Decimal

import pytest
from django.contrib.auth.models import User
from rest_framework.test import APIClient

from apps.catalog.models import ProductVariant
from apps.core.models import Store
from apps.cyber import phones
from apps.cyber.models import PhoneModel, ProtectorCompatibility, ProtectorFitChange, ScreenProtector
from apps.inventory.models import StockAdjustment
from apps.tenancy.context import organization_context
from apps.tenancy.models import Membership, Organization, OrganizationSubscription

pytestmark = pytest.mark.django_db
D = Decimal
AT = "/api/v1/cyber/protectors/"
PACKET = {"code": "SP-001", "name": "Waterdrop glass", "brand": "Kuulaa", "type": "11D full glue", "notch_style": "waterdrop", "buying_price": 50, "selling_price": 150,
          "quantity": 10, "low_stock_level": 2, "storage_location": "Drawer 2", "compatibility": [
              {"brand": "Tecno", "models": ["Spark 8C", "Spark 9"], "status": "printed"}, {"brand": "Redmi", "models": ["Note 11E"], "status": "unclear"}]}


class Shop:
    def __init__(self, slug):
        self.owner_user = User.objects.create_user(f"{slug}-owner", password="Safe-pass-1848")
        self.org = Organization.objects.create(name=slug, slug=slug, owner=self.owner_user)
        OrganizationSubscription.objects.create(organization=self.org, status="ACTIVE")
        with organization_context(self.org):
            Store.objects.create(name="Main")
        self.owner = self.member(self.owner_user, "OWNER")

    def member(self, user, role, **extra):
        Membership.objects.create(user=user, organization=self.org, role=role, **extra)
        client = APIClient()
        client.force_login(user)
        return client

    def employee(self, name, pages=("services", "sales")):
        return self.member(User.objects.create_user(name, password="Safe-pass-1848"), "EMPLOYEE", open_pages=list(pages))

    def check(self, data, **extra):
        response = self.owner.post(f"{AT}import/", {"data": data if isinstance(data, str) else json.dumps(data), **extra}, format="json")
        assert response.status_code == 200, response.content
        return response.json()

    def save(self, data, **extra):
        checked = self.check(data, **extra)
        response = self.owner.post(f"{AT}import/", {"data": data if isinstance(data, str) else json.dumps(data), "commit": True, "seen": checked["seen"], **extra}, format="json")
        assert response.status_code == 201, response.content
        return response.json()

    def search(self, text, client=None):
        response = (client or self.owner).get(f"{AT}search/", {"q": text})
        assert response.status_code == 200, response.content
        return response.json()

    def phones(self, text):
        return [(g["brand"], g["name"], g["exact"]) for g in self.search(text)["groups"]]

    def one(self, code="SP-001"):
        return next(row for row in self.owner.get(AT).json()["protectors"] if row["code"] == code)


@pytest.fixture
def shop():
    return Shop("glass-shop")


def glass(code, *models, brand="Samsung", status="printed", **values):
    return {**PACKET, "code": code, "name": f"Glass {code}", "compatibility": [{"brand": brand, "models": list(models), "status": status}], **values}


def test_names_are_read_the_same_however_they_are_written():
    assert {phones.compact(t) for t in ("Spark 8C", "spark8c", "SPARK-8c", "spark/8 c")} == {"spark8c"}
    assert phones.compact("Spark 40 Pro+") != phones.compact("Spark 40 Pro")
    for given, kept in ((("samsung", "Galaxy A03s"), ("Samsung", "A03s")), (("Samsung", "Samsung A15"), ("Samsung", "A15")), (("Infinix Hot", "10 Play"), ("Infinix", "Hot 10 Play")),
                        (("Xiaomi", "Redmi Note 11E"), ("Redmi", "Note 11E")), (("Xiaomi Redmi", "9A"), ("Redmi", "9A")), (("VIVO", "iQOO Z6"), ("iQOO", "Z6")),
                        (("Apple", "11 Pro"), ("Apple", "iPhone 11 Pro")), (("iPhone", "XR"), ("Apple", "iPhone XR")), (("TECNO", "Tecno"), ("Tecno", "Tecno"))):
        assert phones.identify(*given) == kept
    assert phones.understand("tecno spark 8c") == phones.understand("tecnospark8c") == phones.understand("Spark-8C tecno") == ("Tecno", "spark8c")
    assert phones.understand("spark8c") == (None, "spark8c") and phones.understand("iphone 11") == ("Apple", "11")


def test_a_phone_is_found_however_it_is_typed(shop):
    shop.save(PACKET)
    for text in ("spark8c", "Spark 8C", "tecno spark 8c", "TECNO spark-8c", "spark/8c", "tecnospark8c"):
        found = shop.search(text)
        assert found["found"] and [(g["brand"], g["name"]) for g in found["groups"]][0] == ("Tecno", "Spark 8C"), text
    offer = shop.search("spark 8c")["groups"][0]["protectors"][0]
    assert (offer["code"], offer["place"], D(str(offer["quantity"])), D(str(offer["selling_price"])), offer["fit"]) == ("SP-001", "Drawer 2", 10, 150, "printed")
    for text in ("redmi note 11e", "xiaomi note 11e", "Xiaomi Redmi Note 11E", "note11e"):
        assert shop.phones(text)[0] == ("Redmi", "Note 11E", True), text
    assert shop.search("note 11e")["groups"][0]["protectors"][0]["fit"] == "unclear"


def test_brands_sold_under_another_are_found_but_not_mixed_up(shop):
    shop.save([glass("SP-1", "14", brand="Xiaomi"), glass("SP-2", "14", brand="Redmi"), glass("SP-3", "iQOO Z6", brand="Vivo"), glass("SP-4", "10 Play", brand="Infinix Hot")])
    assert shop.phones("xiaomi 14") == [("Xiaomi", "14", True), ("Redmi", "14", True)]
    assert shop.phones("redmi 14") == [("Redmi", "14", True)]
    assert shop.phones("vivo z6") == shop.phones("iqoo z6") == [("iQOO", "Z6", True)]
    assert shop.phones("infinix hot 10 play") == shop.phones("hot10play") == [("Infinix", "Hot 10 Play", True)]


def test_the_exact_phone_comes_first_and_near_names_stay_apart(shop):
    shop.save([glass("SP-1", "A03s"), glass("SP-2", "A03 Core"), glass("SP-3", "A03"), glass("SP-4", "A15 5G")])
    found = shop.search("A03")
    assert [(g["name"], g["exact"], [p["code"] for p in g["protectors"]]) for g in found["groups"]] == [("A03", True, ["SP-3"]), ("A03 Core", False, ["SP-2"]), ("A03s", False, ["SP-1"])]
    assert shop.phones("A03s") == [("Samsung", "A03s", True)]
    only_5g = shop.search("a15")
    assert not only_5g["found"] and only_5g["groups"][0]["exact"] is False  # the 4G A15 is another phone


def test_a_samsung_is_never_answered_with_an_oppo(shop):
    shop.save(glass("SP-1", "A15", brand="Oppo"))
    assert shop.phones("A15") == [("Oppo", "A15", True)]
    samsung = shop.search("Samsung A15")
    assert (samsung["found"], samsung["groups"], samsung["suggestions"]) == (False, [], [])


def test_no_match_gives_names_to_look_at_not_fits(shop):
    shop.save([glass("SP-1", "Spark 8C", brand="Tecno"), glass("SP-2", "Reno 5", brand="Oppo")])
    found = shop.search("spark 8d")
    assert not found["found"] and not found["groups"] and [s["name"] for s in found["suggestions"]] == ["Spark 8C"]
    assert shop.search("")["groups"] == []


def test_in_stock_comes_first_and_what_does_not_fit_is_never_offered(shop):
    shop.save([glass("SP-1", "A05", quantity=0), glass("SP-2", "A05", status="unclear"), glass("SP-3", "A05", status="does_not_fit"), glass("SP-4", "A06", status="does_not_fit"),
               glass("SP-5", "A05", is_active=False)])
    assert [(p["code"], D(str(p["quantity"]))) for p in shop.search("a05")["groups"][0]["protectors"]] == [("SP-2", 10), ("SP-1", 0)]
    nothing = shop.search("A06")
    assert not nothing["found"] and nothing["groups"][0]["protectors"] == []


def test_import_shows_everything_first_and_then_makes_real_stock(shop):
    checked = shop.check(PACKET)
    assert checked["summary"] == {"new": 1, "updated": 0, "same": 0, "error": 0} and checked["new_phones"] == 3
    with organization_context(shop.org):
        assert not ScreenProtector.objects.exists() and not PhoneModel.objects.exists()
    shop.save("```json\n" + json.dumps(PACKET) + "\n```")
    with organization_context(shop.org):
        variant = ProductVariant.objects.get(sku="SP-001")
        assert (variant.product.name, variant.product.brand.name, variant.selling_price, variant.minimum_stock) == ("Waterdrop glass", "Kuulaa", 150, 2)
        assert not variant.product.ecommerce_visible and not variant.product.online_orderable
    row = shop.one()
    assert (D(str(row["quantity"])), D(str(row["buying_price"])), D(str(row["profit"]))) == (10, 50, 100)
    assert shop.check(PACKET)["summary"]["same"] == 1
    assert shop.owner.post(f"{AT}import/", {"data": PACKET, "commit": True, "seen": "x"}, format="json").status_code == 400


def test_a_new_one_needs_its_numbers_and_bad_rows_save_nothing(shop):
    for key in ("name", "quantity", "buying_price", "selling_price"):
        row = shop.check([{k: v for k, v in PACKET.items() if k != key}])["rows"][0]
        assert row["action"] == "error" and key.replace("_", " ") in row["errors"][0]
    bad = [PACKET, glass("SP-2", "A03/A03s"), glass("SP-3", "A05", quantity=-1), glass("SP-4", "A05", status="maybe"), glass("sp-001", "A05"), {**PACKET, "code": ""},
           glass("SP-6", "A05", selling_price=True), glass("SP-7", "A05", quantity=1.5)]
    checked = shop.check(bad)
    assert checked["summary"]["error"] == 8
    refused = shop.owner.post(f"{AT}import/", {"data": bad, "commit": True, "seen": checked["seen"]}, format="json")
    assert refused.status_code == 400 and "Nothing was saved" in refused.json()["detail"]
    assert shop.owner.post(f"{AT}import/", {"data": "{oops"}, format="json").status_code == 400
    assert shop.owner.get(AT).json()["protectors"] == []


def test_importing_again_changes_only_what_is_given(shop):
    shop.save(PACKET)
    partial = {"code": "sp-001", "selling_price": 200, "quantity": None, "buying_price": None, "notes": "", "storage_location": ""}
    row = shop.check(partial)["rows"][0]
    assert row["action"] == "updated" and row["changes"] == [{"field": "selling_price", "old": "150.00", "new": "200.00"}] and not row["warnings"]
    shop.save(partial)
    after = shop.one()
    assert (D(str(after["selling_price"])), D(str(after["quantity"])), D(str(after["buying_price"])), after["place"], after["phones"]) == (200, 10, 50, "Drawer 2", 3)
    # A count: fewer is a loss, more is found stock, both as stock adjustments. A new price is for units added from now.
    shop.save({"code": "SP-001", "quantity": 7})
    shop.save({"code": "SP-001", "quantity": 9, "buying_price": 60})
    after = shop.one()
    assert (D(str(after["quantity"])), D(str(after["buying_price"]))) == (9, 60)
    with organization_context(shop.org):
        assert [(a.reason, a.amount) for a in StockAdjustment.objects.order_by("pk")] == [("Physical count variance", -3), ("Found stock", 2)]
        assert sorted(lot.unit_cost for lot in ProductVariant.objects.get(sku="SP-001").lots.all()) == [50, 60]


def test_zero_and_selling_at_a_loss_are_warned_about_but_allowed(shop):
    assert "below the buying price" in " ".join(shop.check({**PACKET, "selling_price": 40})["rows"][0]["warnings"])
    shop.save({**PACKET, "selling_price": 40})
    warnings = " ".join(shop.check({"code": "SP-001", "quantity": 0, "selling_price": 0})["rows"][0]["warnings"])
    assert "stock to 0" in warnings and "selling price to 0" in warnings
    shop.save({"code": "SP-001", "quantity": 0, "selling_price": 0})
    assert D(str(shop.one()["quantity"])) == 0 and D(str(shop.one()["selling_price"])) == 0
    free = glass("SP-9", "A05", buying_price=0)
    shop.save(free)
    shop.save({"code": "SP-9", "quantity": 12})
    assert D(str(shop.one("SP-9")["quantity"])) == 12 and shop.check({**free, "quantity": 12})["summary"]["same"] == 1
    shop.save({"code": "SP-9", "buying_price": 30})
    with organization_context(shop.org):
        assert {lot.unit_cost for lot in ProductVariant.objects.get(sku="SP-9").lots.all()} == {30}


def test_something_sold_since_the_check_stops_the_save(shop):
    shop.save(PACKET)
    checked = shop.check({"code": "SP-001", "quantity": 4})
    shop.save({"code": "SP-001", "quantity": 9})
    late = shop.owner.post(f"{AT}import/", {"data": {"code": "SP-001", "quantity": 4}, "commit": True, "seen": checked["seen"]}, format="json")
    assert late.status_code == 400 and "Something changed" in str(late.json()) and D(str(shop.one()["quantity"])) == 9


def test_phones_are_reused_and_take_other_names(shop):
    shop.save(PACKET)
    shop.save([glass("SP-2", "spark-8c", brand="TECNO"), glass("SP-3", {"name": "A03s", "aliases": ["A037", "SM-A037F"]}, {"brand": "Samsung", "name": "Galaxy A04"}), glass("SP-4", "A037")])
    with organization_context(shop.org):
        assert PhoneModel.objects.filter(brand="Tecno").count() == 2 and PhoneModel.objects.filter(brand="Samsung").count() == 2
    assert [p["code"] for p in shop.search("spark 8c")["groups"][0]["protectors"]] == ["SP-001", "SP-2"]
    assert shop.phones("a037") == shop.phones("samsung sm a037f") == [("Samsung", "A03s", True)]
    taken = shop.check(glass("SP-5", {"name": "A04", "aliases": ["A03s"]}))["rows"][0]
    assert taken["action"] == "error" and "already" in taken["errors"][0]


def test_what_was_tested_survives_every_import(shop):
    shop.save(PACKET)
    protector, (spark, nine, note) = shop.one()["id"], [p["id"] for b in reversed(shop.owner.get(f"{AT}{shop.one()['id']}/").json()["brands"]) for p in b["phones"]]
    shop.owner.post(f"{AT}{protector}/fit/", {"phone": spark, "fits": True}, format="json")
    shop.owner.post(f"{AT}{protector}/fit/", {"phone": nine, "fits": False}, format="json")
    again = {**PACKET, "compatibility": [{"brand": "Tecno", "models": ["Spark 8C", "Spark 9"], "status": "unclear"}]}
    checked = shop.check(again)
    assert checked["rows"][0]["phones"]["kept"] == ["Tecno Spark 8C (confirmed)", "Tecno Spark 9 (does not fit)"]
    shop.save(again)
    with organization_context(shop.org):
        assert dict(ProtectorCompatibility.objects.values_list("phone_model_id", "status")) == {spark: "confirmed", nine: "does_not_fit", note: "unclear"}


def test_a_code_of_another_product_is_refused_and_left_alone(shop):
    from apps.catalog.models import Category
    from apps.inventory.services import create_product_with_opening_stock
    with organization_context(shop.org):
        create_product_with_opening_stock(user=shop.owner_user, product_data={"name": "USB cable", "category": Category.objects.create(name="Cables", slug="cables")},
                                          variant_data={"sku": "SP-001", "selling_price": D(100)})
    row = shop.check(PACKET)["rows"][0]
    assert row["action"] == "error" and "USB cable" in row["errors"][0]
    assert shop.owner.post(f"{AT}import/", {"data": PACKET, "commit": True, "seen": shop.check(PACKET)["seen"]}, format="json").status_code == 400
    with organization_context(shop.org):
        variant = ProductVariant.objects.get(sku="SP-001")
        assert (variant.product.name, variant.selling_price) == ("USB cable", 100) and not ScreenProtector.objects.exists()


def test_a_tap_is_kept_with_who_and_before_and_can_be_undone(shop):
    shop.save(PACKET)
    staff, other = shop.employee("njeri"), shop.employee("otieno")
    protector, phone = shop.one()["id"], shop.search("spark 8c")["groups"][0]["id"]
    tapped = staff.post(f"{AT}{protector}/fit/", {"phone": phone, "fits": False}, format="json").json()["change"]
    assert (tapped["old_status"], tapped["new_status"], tapped["by"], tapped["can_undo"]) == ("printed", "does_not_fit", "njeri", True)
    assert not shop.search("spark 8c")["found"]
    assert other.post(f"{AT}changes/{tapped['id']}/undo/").status_code == 400
    assert staff.post(f"{AT}changes/{tapped['id']}/undo/").json() == {"status": "printed"}
    assert staff.post(f"{AT}changes/{tapped['id']}/undo/").status_code == 400 and shop.search("spark 8c")["found"]
    staff.post(f"{AT}{protector}/fit/", {"phone": phone, "fits": True}, format="json")
    history = shop.owner.get(f"{AT}changes/").json()["changes"]
    assert [(c["by"], c["kind"], c["old_status"], c["new_status"]) for c in history] == [
        ("njeri", "test", "printed", "confirmed"), ("njeri", "undo", "does_not_fit", "printed"), ("njeri", "test", "printed", "does_not_fit")]
    assert staff.get(f"{AT}changes/").status_code == 403
    assert shop.owner.delete(f"{AT}{protector}/phones/{phone}/").status_code == 204 and not shop.search("spark 8c")["found"]
    with organization_context(shop.org):
        assert ProtectorFitChange.objects.first().kind == "removed"


def test_only_the_owner_or_an_admin_sees_costs_and_changes_protectors(shop):
    shop.save(PACKET)
    pk = shop.one()["id"]
    admin = shop.member(User.objects.create_user("glass-admin", password="Safe-pass-1848"), "ADMIN")
    manager = shop.member(User.objects.create_user("glass-manager", password="Safe-pass-1848"), "MANAGER")
    staff = shop.employee("wanjiru")
    assert D(str(admin.get(f"{AT}{pk}/").json()["buying_price"])) == 50
    for client in (staff, manager):
        for path in (AT, f"{AT}{pk}/", f"{AT}search/?q=spark"):
            body = client.get(path)
            assert body.status_code == 200 and b"buying_price" not in body.content and b"profit" not in body.content
        assert client.post(f"{AT}import/", {"data": PACKET}, format="json").status_code == 403
        assert client.delete(f"{AT}{pk}/phones/1/").status_code == 403
    assert APIClient().get(AT).status_code in (401, 403)
    assert shop.employee("no-services", pages=("mpesa",)).get(AT).status_code == 403


def test_one_broken_in_fitting_leaves_the_stock_without_a_sale(shop):
    from apps.commerce.models import Sale
    shop.save(PACKET)
    pk = shop.one()["id"]
    body = {"quantity": 1, "idempotency_key": "tap-123456"}
    for _ in range(2):  # a double tap counts once
        assert D(str(shop.owner.post(f"{AT}{pk}/damaged/", body, format="json").json()["quantity"])) == 9
    assert shop.owner.post(f"{AT}{pk}/damaged/", {"quantity": 50, "idempotency_key": "tap-654321"}, format="json").status_code == 400
    assert shop.employee("kamau").post(f"{AT}{pk}/damaged/", body, format="json").status_code == 403  # no Products page: no stock changes
    assert shop.employee("akinyi", pages=("services", "products")).post(f"{AT}{pk}/damaged/", {**body, "idempotency_key": "tap-777777"}, format="json").status_code == 200
    with organization_context(shop.org):
        assert not Sale.objects.exists() and [(a.reason, a.amount) for a in StockAdjustment.objects.all()] == [("Damaged item", -1)] * 2
    assert D(str(shop.one()["quantity"])) == 8


def test_a_sale_at_the_till_takes_it_off_the_same_stock(shop):
    from apps.inventory.services import complete_sale
    shop.save(PACKET)
    with organization_context(shop.org):
        variant = ProductVariant.objects.get(sku="SP-001")
        complete_sale(lines=[{"variant_id": variant.pk, "variant": variant, "quantity": 2, "unit_price": variant.selling_price}], channel="POS", number="S-1", user=shop.owner_user)
    assert D(str(shop.search("spark 8c")["groups"][0]["protectors"][0]["quantity"])) == 8


def test_another_business_sees_and_changes_nothing(shop):
    shop.save(PACKET)
    pk, phone = shop.one()["id"], shop.search("spark 8c")["groups"][0]["id"]
    other = Shop("other-shop")
    assert other.owner.get(AT).json()["protectors"] == [] and other.search("spark 8c")["groups"] == []
    assert other.owner.get(f"{AT}{pk}/").status_code == 404
    assert other.owner.post(f"{AT}{pk}/fit/", {"phone": phone, "fits": True}, format="json").status_code == 404
    assert other.owner.post(f"{AT}{pk}/damaged/", {"quantity": 1, "idempotency_key": "tap-123456"}, format="json").status_code == 404
    other.save({**PACKET, "quantity": 3})  # the same code in another shop is its own
    assert (D(str(other.one()["quantity"])), D(str(shop.one()["quantity"]))) == (3, 10)


NUMBER_BOXES = ["quantity", "buying_price", "selling_price"]


@pytest.mark.parametrize("key", NUMBER_BOXES)
@pytest.mark.parametrize("blank", ["", "  ", None])
def test_a_blank_number_in_an_import_leaves_it_as_it_was(shop, key, blank):
    shop.save(PACKET)
    row = shop.check({"code": "SP-001", "type": "Matte", key: blank})["rows"][0]
    assert row["action"] == "updated" and [change["field"] for change in row["changes"]] == ["type"] and not row["warnings"]
    shop.save({"code": "SP-001", "type": "Matte", key: blank})
    assert [D(str(shop.one()[name])) for name in NUMBER_BOXES] == [10, 50, 150]
    assert "needs its" in shop.check({**PACKET, "code": "SP-2", key: blank})["rows"][0]["errors"][0]


@pytest.mark.parametrize("key", NUMBER_BOXES)
def test_a_number_emptied_in_the_edit_form_is_an_error_never_zero(shop, key):
    shop.save(PACKET)
    data = {"code": "SP-001", "type": "Matte", key: ""}
    checked = shop.check(data, form=True)
    assert checked["rows"][0]["action"] == "error" and "cannot be left empty" in checked["rows"][0]["errors"][0]
    refused = shop.owner.post(f"{AT}import/", {"data": json.dumps(data), "form": True, "commit": True, "seen": checked["seen"]}, format="json")
    assert refused.status_code == 400
    assert [D(str(shop.one()[name])) for name in NUMBER_BOXES] == [10, 50, 150]
    zero = shop.check({"code": "SP-001", key: 0})["rows"][0]
    assert zero["action"] == "updated" and "to 0" in " ".join(zero["warnings"])


def test_more_can_be_added_to_what_is_there_while_sorting(shop):
    def pile(**values):
        return {**{k: v for k, v in PACKET.items() if k != "quantity"}, **values}
    shop.save(pile(add_quantity=2))  # a new code starts with them
    assert D(str(shop.one()["quantity"])) == 2
    more = {"code": "SP-001", "add_quantity": 3, "compatibility": [{"brand": "Samsung", "models": ["A03"], "status": "printed"}]}
    row = shop.check(more)["rows"][0]
    assert (row["action"], row["added"], row["warnings"]) == ("updated", "3", [])
    assert [(c["field"], D(c["old"]), D(c["new"])) for c in row["changes"]] == [("quantity", 2, 5)]
    shop.save(more)
    after = shop.one()
    assert (D(str(after["quantity"])), after["phones"], D(str(after["selling_price"]))) == (5, 4, 150)
    with organization_context(shop.org):
        assert not StockAdjustment.objects.exists()  # already the business's: neither found stock nor a gain
        assert [lot.unit_cost for lot in ProductVariant.objects.get(sku="SP-001").lots.all()] == [50, 50]
    assert "already saved" in shop.check(more)["rows"][0]["warnings"][0]
    assert not shop.check({**more, "add_quantity": 1})["rows"][0]["warnings"]
    for wrong in ({"quantity": 5}, {"add_quantity": 0}, {"add_quantity": -1}, {"add_quantity": 1.5}):
        assert shop.check({**more, **wrong})["rows"][0]["action"] == "error"
    assert "Put them together" in shop.check([more, more])["rows"][0]["errors"][0]
    assert shop.check({"code": "SP-001", "add_quantity": None, "type": "11D full glue"})["summary"]["same"] == 1
