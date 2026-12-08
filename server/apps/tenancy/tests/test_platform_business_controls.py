"""The platform administrator switches a business off and on, and deletes for good a business that is switched off or not paying."""
from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounting.models import ExpenseCategory, JournalEntry
from apps.accounting.services import record_expense
from apps.catalog.models import Product
from apps.core.models import AuditLog, Store
from apps.inventory.adjustments import adjust_stock
from apps.inventory.models import Movement, StockAdjustment
from apps.inventory.services import complete_sale
from apps.tenancy.context import organization_context
from apps.tenancy.models import Membership, Organization, OrganizationSubscription, SubscriptionPayment, SubscriptionPlan
from apps.tenancy.tests.test_isolation import businesses  # noqa: F401

pytestmark = pytest.mark.django_db


def platform_admin():
    user = User.objects.create_user("platform-owner", password="Safe-pass-1848", is_superuser=True, is_staff=True)
    client = APIClient()
    client.force_login(user)
    return client


def path(org):
    return f"/api/v1/tenancy/platform-admin/businesses/{org.pk}/"


def test_a_switched_off_business_is_closed_to_its_staff_until_switched_back_on(businesses):
    a, b = businesses
    admin = platform_admin()
    assert a["client"].get("/api/v1/catalog/products/").status_code == 200
    off = admin.patch(path(a["org"]), {"active": False, "note": "Fraud report"}, format="json")
    assert off.status_code == 200, off.content
    assert off.json()["active"] is False
    assert a["client"].get("/api/v1/catalog/products/").status_code == 403
    me = a["client"].get("/api/v1/auth/me/").json()
    assert me["organization"] is None and me["switched_off_businesses"] == ["Alpha"]
    assert b["client"].get("/api/v1/catalog/products/").status_code == 200
    assert admin.get("/api/v1/tenancy/platform-admin/overview/").json()["summary"]["switched_off"] == 1
    with organization_context(a["org"]):
        assert AuditLog.objects.filter(action="BUSINESS_DEACTIVATED").count() == 1
    assert admin.patch(path(a["org"]), {"active": True}, format="json").json()["active"] is True
    assert a["client"].get("/api/v1/catalog/products/").status_code == 200


def test_only_the_platform_admin_can_switch_off_or_delete(businesses):
    a, b = businesses
    assert a["client"].patch(path(b["org"]), {"active": False}, format="json").status_code == 403
    assert a["client"].delete(path(b["org"]), {"confirm_name": "Beta"}, format="json").status_code == 403
    assert Organization.objects.get(pk=b["org"].pk).active


def paying(org, days_left=20):
    plan, _ = SubscriptionPlan.objects.get_or_create(code="BASIC", defaults={"name": "Basic", "price": 500})
    SubscriptionPayment.objects.create(organization=org, plan=plan, amount=500, status="PAID", paid_at=timezone.now())
    OrganizationSubscription.objects.filter(organization=org).update(plan=plan, status="ACTIVE", ends_at=timezone.now() + timedelta(days=days_left))


def deletable(admin, org):
    return admin.get(path(org)).json()["deletable"]


def test_a_paying_business_must_be_switched_off_before_it_can_be_deleted(businesses):
    a, _ = businesses
    admin = platform_admin()
    paying(a["org"])
    assert not deletable(admin, a["org"])
    refused = admin.delete(path(a["org"]), {"confirm_name": "Alpha", "password": "Safe-pass-1848"}, format="json")
    assert refused.status_code == 400 and "paying" in refused.json()["detail"]
    admin.patch(path(a["org"]), {"active": False}, format="json")
    assert deletable(admin, a["org"])
    assert admin.delete(path(a["org"]), {"confirm_name": "Alpha", "password": "Safe-pass-1848"}, format="json").status_code == 200


def test_a_business_that_never_paid_can_be_deleted_while_still_on(businesses):
    a, _ = businesses
    admin = platform_admin()
    OrganizationSubscription.objects.filter(organization=a["org"]).update(status="TRIAL", ends_at=timezone.now() + timedelta(days=10))
    assert deletable(admin, a["org"])
    response = admin.delete(path(a["org"]), {"confirm_name": "Alpha", "password": "Safe-pass-1848"}, format="json")
    assert response.status_code == 200, response.content
    assert not Organization.objects.filter(pk=a["org"].pk).exists()


def test_a_business_whose_subscription_ended_can_be_deleted_while_still_on(businesses):
    a, _ = businesses
    admin = platform_admin()
    paying(a["org"])
    OrganizationSubscription.objects.filter(organization=a["org"]).update(ends_at=timezone.now() - timedelta(days=1))
    assert deletable(admin, a["org"])
    assert admin.delete(path(a["org"]), {"confirm_name": "Alpha", "password": "Safe-pass-1848"}, format="json").status_code == 200


def test_a_free_business_must_be_switched_off_before_it_can_be_deleted(businesses):
    a, _ = businesses
    admin = platform_admin()
    OrganizationSubscription.objects.filter(organization=a["org"]).update(complimentary=True)
    assert not deletable(admin, a["org"])
    assert admin.delete(path(a["org"]), {"confirm_name": "Alpha", "password": "Safe-pass-1848"}, format="json").status_code == 400


def test_deleting_needs_the_business_name_typed(businesses):
    a, _ = businesses
    admin = platform_admin()
    admin.patch(path(a["org"]), {"active": False}, format="json")
    assert admin.delete(path(a["org"]), {"confirm_name": "alpha"}, format="json").status_code == 400
    assert Organization.objects.filter(pk=a["org"].pk).exists()


def test_deleting_needs_the_administrators_sign_in_password(businesses):
    a, _ = businesses
    admin = platform_admin()
    admin.patch(path(a["org"]), {"active": False}, format="json")
    for password in ("", "safe-pass-1848", "Pages-pass-77"):  # none, wrong case, another password
        response = admin.delete(path(a["org"]), {"confirm_name": "Alpha", "password": password}, format="json")
        assert response.status_code == 400 and response.json()["code"] == "wrong_password"
    assert Organization.objects.filter(pk=a["org"].pk).exists()


def test_deleting_removes_the_business_and_its_books_and_leaves_others_untouched(businesses):
    a, b = businesses
    with organization_context(a["org"]):
        complete_sale(lines=[{"variant": a["variant"], "quantity": 1}], channel="POS", number="S-1", user=a["user"])
        record_expense(user=a["user"], category=ExpenseCategory.objects.create(name="Rent"), unit="SHOP", method="CASH",
                       amount=200, description="Rent", key="rent")
        adjust_stock(user=a["user"], variant_id=a["variant"].pk, shelf_id=a["shelf"].pk, expected_quantity=4, counted_quantity=6,
                     reason="Opening stock correction", notes="Found two more on the shelf during the count.", reference="C-1",
                     idempotency_key="c-1", confirmed=True, lot_id=a["lot"].pk)
        assert JournalEntry.objects.exists() and StockAdjustment.objects.exists()
    with organization_context(b["org"]):
        complete_sale(lines=[{"variant": b["variant"], "quantity": 1}], channel="POS", number="S-1", user=b["user"])
        beta_journals = JournalEntry.objects.count()
    admin = platform_admin()
    admin.patch(path(a["org"]), {"active": False}, format="json")
    response = admin.delete(path(a["org"]), {"confirm_name": "Alpha", "password": "Safe-pass-1848"}, format="json")
    assert response.status_code == 200, response.content
    assert response.json()["deleted"] == "Alpha" and response.json()["records"] > 0
    assert not Organization.objects.filter(pk=a["org"].pk).exists()
    assert not Membership.objects.filter(organization_id=a["org"].pk).exists()
    assert not OrganizationSubscription.objects.filter(organization_id=a["org"].pk).exists()
    with organization_context(a["org"]):
        assert not Store.objects.exists() and not Product.objects.exists() and not JournalEntry.objects.exists()
        assert not Movement.objects.exists()
    with organization_context(b["org"]):
        assert JournalEntry.objects.count() == beta_journals and Product.objects.exists()
    assert User.objects.filter(pk=a["user"].pk).exists()  # people keep their accounts
    # The books are still protected for everyone else.
    with organization_context(b["org"]), pytest.raises(Exception):
        JournalEntry.objects.all().delete()
