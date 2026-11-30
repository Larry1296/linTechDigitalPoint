"""A kinyozi's barbers: who did each service, what each one brought in, what their share earned, and paying them."""
from decimal import Decimal
from uuid import uuid4

import pytest

from apps.accounting.models import Expense
from apps.cyber.models import CyberJob
from apps.tenancy.context import organization_context

from .test_checkout import CHECKOUTS, _charge, _pay
from .test_income import _record, cyber  # noqa: F401

pytestmark = pytest.mark.django_db
D = Decimal
WORKERS = "/api/v1/cyber/workers/"


def _worker(owner, name, share):
    response = owner.post(WORKERS, {"name": name, "phone": "0711000000", "pay_share": share}, format="json")
    assert response.status_code == 201, response.content
    return response.json()["id"]


def test_each_service_names_who_did_it_and_each_worker_earns_their_share(cyber):
    owner, till, org, printing, typing = cyber
    juma = _worker(owner, "Juma", "40")
    akinyi = _worker(owner, "Akinyi", "0")  # on a salary
    service = printing.variant.product_id
    # Once workers are listed, a service done names who did it.
    refused = _record(owner, service, printing.pk, "10", "w0")
    assert refused.status_code == 400 and "who did it" in str(refused.content)
    assert _record(owner, service, printing.pk, "10", "w1", worker_id=juma).status_code == 201       # 100
    assert _record(owner, service, printing.pk, "5", "w1", worker_id=juma).status_code == 201        # same key: once
    assert _record(owner, typing.variant.product_id, typing.pk, "2", "w2", worker_id=akinyi).status_code == 201  # 100
    # Paid at the checkout, as the till's staff do.
    checkout = _charge(till, printing, quantity="20", worker_id=juma)                                       # 200
    assert _pay(till, checkout, method="CASH", amount="200", idempotency_key=uuid4().hex).status_code in (200, 201)

    rows = {row["name"]: row for row in owner.get(WORKERS).json()["workers"]}
    assert (rows["Juma"]["all"]["services"], D(str(rows["Juma"]["all"]["brought_in"])), D(str(rows["Juma"]["all"]["earned"]))) == (2, D("300"), D("120"))
    assert D(str(rows["Akinyi"]["all"]["earned"])) == 0 and D(str(rows["Akinyi"]["all"]["brought_in"])) == D("100")

    # A share changed later never changes what was already earned.
    assert owner.patch(f"{WORKERS}{juma}/", {"pay_share": "50"}, format="json").status_code == 200
    assert D(str(owner.get(f"{WORKERS}{juma}/").json()["to_pay"])) == D("120")

    # Paying is a Staff pay expense; what is still to pay goes down; a double click pays once.
    key = uuid4().hex
    for _ in range(2):
        paid = owner.post(f"{WORKERS}{juma}/pay/", {"amount": "100", "payment_method": "MPESA", "idempotency_key": key}, format="json")
        assert paid.status_code == 201, paid.content
    assert (D(str(paid.json()["paid"])), D(str(paid.json()["to_pay"]))) == (D("100"), D("20"))
    with organization_context(org):
        expense = Expense.objects.get()
        assert (expense.category.name, expense.amount, expense.description) == ("Staff pay", D("100"), "Pay for Juma")

    # Cancelling that expense in Money spent takes it off what Juma was paid.
    assert owner.post(f"/api/v1/accounting/expenses/{expense.pk}/cancel/", {"reason": "Wrong amount"}, format="json").status_code == 200
    assert D(str(owner.get(f"{WORKERS}{juma}/").json()["to_pay"])) == D("120")

    # A deleted sale is not work done.
    with organization_context(org):
        sale_id = CyberJob.objects.filter(worker_id=juma).order_by("pk").first().sale_id
    assert owner.post(f"/api/v1/commerce/sales/{sale_id}/delete/", {"reason": "Recorded twice"}, format="json").status_code in (200, 201)
    juma_row = owner.get(f"{WORKERS}{juma}/").json()
    assert (juma_row["all"]["services"], D(str(juma_row["all"]["earned"]))) == (1, D("80"))


def test_staff_choose_who_did_it_but_never_see_pay(cyber):
    owner, till, org, printing, _ = cyber
    _worker(owner, "Juma", "40")
    listed = till.get(WORKERS)
    assert listed.status_code == 200 and listed.json() == {"workers": [{"id": listed.json()["workers"][0]["id"], "name": "Juma", "active": True}]}
    assert till.post(WORKERS, {"name": "Otieno"}, format="json").status_code == 403
    assert till.get(f"{WORKERS}{listed.json()['workers'][0]['id']}/").status_code == 403


def test_a_worker_who_left_is_kept_but_cannot_be_chosen(cyber):
    owner, _, org, printing, _ = cyber
    juma = _worker(owner, "Juma", "40")
    assert owner.post(WORKERS, {"name": " juma "}, format="json").status_code == 400  # one Juma, however it is typed
    assert owner.patch(f"{WORKERS}{juma}/", {"active": False}, format="json").status_code == 200
    service = printing.variant.product_id
    assert _record(owner, service, printing.pk, "1", "x", worker_id=juma).status_code == 400
    # With nobody left at work, services are recorded without naming anyone.
    assert _record(owner, service, printing.pk, "1", "y").status_code == 201
