"""The people who do the services (barbers, stylists, fundis), what each one's work brings in, and their pay.

Every service recorded as done names who did it (once a business lists its workers). A worker on a share earns that
part of what their services bring in, at the share each job was done at; one on a salary has a share of 0. Paying a
worker is a paid expense under Staff pay, so the business's profit counts it the day it is paid, and the page shows
what is still to pay. Only services whose sale still stands count, as for income anywhere else (income.py).

Who did a service is anyone's to choose when recording it; the figures and pay are the owner's side of the business.
"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db import IntegrityError, transaction
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.core.permissions import HasLinTechPermission
from apps.tenancy.permissions import has_business_permission

from .models import CyberJob, ServiceWorker, WorkerPayment

ZERO = Decimal("0")
CENT = Decimal("0.01")
STAFF_PAY = "Staff pay"


def _can_record(user):
    return has_business_permission(user, "cyber.add_cyberjob")


def _can_manage(user):
    return has_business_permission(user, "cyber.change_serviceworker")


def _periods():
    today = timezone.localdate()
    return {"week": today - timedelta(days=today.weekday()), "month": today.replace(day=1), "all": date(1900, 1, 1)}


def _done():
    """Completed jobs whose sale still stands."""
    return CyberJob.objects.filter(status="COMPLETED", sale__status="COMPLETED", worker__isnull=False)


EARNED = ExpressionWrapper(F("total") * F("worker_share") / 100, output_field=DecimalField(max_digits=16, decimal_places=4))


def _work(jobs):
    """{period: {worker_id: {"services", "brought_in", "earned"}}}."""
    result = {}
    for period, start in _periods().items():
        result[period] = {row["worker_id"]: {"services": row["services"], "brought_in": row["brought_in"] or ZERO,
                                             "earned": (row["earned"] or ZERO).quantize(CENT, ROUND_HALF_UP)}
                          for row in jobs.filter(completed_at__date__gte=start).values("worker_id")
                          .annotate(services=Count("id"), brought_in=Sum("total"), earned=Sum(EARNED))}
    return result


def _standing(payments):
    """Payments whose expense was not cancelled in Money spent."""
    from apps.accounting.models import JournalEntry
    payments = list(payments)
    cancelled = set(JournalEntry.objects.filter(source_key__in=[f"expense-cancel:{p.expense_id}" for p in payments])
                    .values_list("source_key", flat=True))
    return [p for p in payments if f"expense-cancel:{p.expense_id}" not in cancelled]


def _row(worker, work, paid, manage):
    row = {"id": worker.pk, "name": worker.name, "active": worker.active}
    if not manage:
        return row
    empty = {"services": 0, "brought_in": ZERO, "earned": ZERO}
    figures = {period: work[period].get(worker.pk, empty) for period in _periods()}
    row.update(phone=worker.phone, pay_share=worker.pay_share, **figures, paid=paid,
               to_pay=max(ZERO, figures["all"]["earned"] - paid))
    return row


def _paid_by_worker():
    totals = defaultdict(lambda: ZERO)
    for payment in _standing(WorkerPayment.objects.all()):
        totals[payment.worker_id] += payment.amount
    return totals


class WorkerInput(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    phone = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    pay_share = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=ZERO, max_value=Decimal("100"), required=False, default=ZERO)
    active = serializers.BooleanField(required=False, default=True)

    def validate_name(self, value):
        value = " ".join(value.split())
        if not value:
            raise ValidationError("Enter the worker's name.")
        return value


def _save(worker, data):
    if "name" in data and ServiceWorker.objects.filter(name__iexact=data["name"]).exclude(pk=worker.pk).exists():
        raise ValidationError({"name": "There is already a worker with this name."})
    for field, value in data.items():
        setattr(worker, field, value)
    try:
        with transaction.atomic():
            worker.save()
    except IntegrityError as exc:
        raise ValidationError({"name": "There is already a worker with this name."}) from exc
    return worker


@api_view(["GET", "POST"])
@permission_classes([HasLinTechPermission])
def workers(request):
    """GET: the workers; their figures and pay only for whoever manages them. POST: add a worker."""
    manage = _can_manage(request.user)
    if request.method == "POST":
        if not (manage and has_business_permission(request.user, "cyber.add_serviceworker")):
            raise PermissionDenied()
        form = WorkerInput(data=request.data)
        form.is_valid(raise_exception=True)
        worker = _save(ServiceWorker(), form.validated_data)
        return Response(_row(worker, _work(_done().filter(worker=worker)), ZERO, True), status=201)
    if not (_can_record(request.user) or manage):
        raise PermissionDenied()
    rows = ServiceWorker.objects.all()
    if not manage:
        rows = rows.filter(active=True)
    work, paid = (_work(_done()), _paid_by_worker()) if manage else ({}, {})
    result = [_row(worker, work, paid.get(worker.pk, ZERO), manage) for worker in rows]
    if not manage:
        return Response({"workers": result})
    totals = {period: {key: sum((row[period][key] for row in result), ZERO) for key in ("services", "brought_in", "earned")}
              for period in _periods()}
    return Response({"workers": result, "totals": {**totals, "paid": sum((r["paid"] for r in result), ZERO),
                                                   "to_pay": sum((r["to_pay"] for r in result), ZERO)}})


def _detail(worker):
    payments = _standing(worker.payments.select_related("expense"))
    paid = sum((p.amount for p in payments), ZERO)
    row = _row(worker, _work(_done().filter(worker=worker)), paid, True)
    recent = (_done().filter(worker=worker).select_related("sale").prefetch_related("lines").order_by("-completed_at", "-pk")[:30])
    row["recent"] = [{"id": job.pk, "number": job.number, "when": job.completed_at, "total": job.total,
                      "earned": (job.total * job.worker_share / 100).quantize(CENT, ROUND_HALF_UP),
                      "services": ", ".join(line.service_name for line in job.lines.all()),
                      "customer": job.walk_in_customer_name} for job in recent]
    row["payments"] = [{"id": p.pk, "amount": p.amount, "paid_on": p.paid_on, "expense_id": p.expense_id,
                        "note": p.expense.description} for p in payments]
    return row


@api_view(["GET", "PATCH"])
@permission_classes([HasLinTechPermission])
def worker(request, pk):
    if not _can_manage(request.user):
        raise PermissionDenied()
    worker = get_object_or_404(ServiceWorker, pk=pk)
    if request.method == "PATCH":
        form = WorkerInput(data=request.data, partial=True)
        form.is_valid(raise_exception=True)
        _save(worker, form.validated_data)
    return Response(_detail(worker))


class PayInput(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=CENT)
    payment_method = serializers.ChoiceField(choices=["CASH", "MPESA", "BANK", "OTHER"], default="CASH")
    paid_on = serializers.DateField(required=False, allow_null=True)
    note = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    idempotency_key = serializers.CharField(max_length=100)


@api_view(["POST"])
@permission_classes([HasLinTechPermission])
def pay_worker(request, pk):
    """Pay given to a worker, out of the services' money: a paid Staff pay expense on the day it was paid."""
    if not (_can_manage(request.user) and has_business_permission(request.user, "accounting.add_expense")):
        raise PermissionDenied()
    from apps.accounting.models import ExpenseCategory
    from apps.accounting.services import record_expense
    form = PayInput(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    paid_on = d.get("paid_on") or timezone.localdate()
    if paid_on > timezone.localdate():
        raise ValidationError({"paid_on": "The day paid cannot be in the future."})
    with transaction.atomic():
        worker = get_object_or_404(ServiceWorker.objects.select_for_update(), pk=pk)
        key = f"worker-pay:{d['idempotency_key']}"
        existing = WorkerPayment.objects.filter(expense__idempotency_key=key).first()
        if not existing:
            category = ExpenseCategory.objects.filter(name__iexact=STAFF_PAY).first() or ExpenseCategory.objects.create(name=STAFF_PAY)
            description = f"Pay for {worker.name}" + (f": {d['note'].strip()}" if d["note"].strip() else "")
            expense = record_expense(user=request.user, category=category, unit="CYBER", method=d["payment_method"], amount=d["amount"],
                                     description=description[:160], key=key, paid=True, incurred_on=paid_on)
            WorkerPayment.objects.create(worker=worker, expense=expense, amount=expense.amount, paid_on=paid_on)
    return Response(_detail(worker), status=201)
