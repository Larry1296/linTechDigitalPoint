from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal
from apps.tenancy.permissions import has_business_permission, is_business_manager, is_employee
from django.db.models import Count, Sum
from django.utils import timezone
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response

from apps.core.permissions import HasLinTechPermission

from .models import MpesaCommissionEntry, MpesaOutlet, MpesaReconciliation, MpesaSession, MpesaTransaction
from .services import (add_provider_reference, correct_transaction, open_session, post_transaction, reconcile_session, record_commission_balance,
                       reverse_transaction, session_balances)


def money_in_operation(outlet):
    """The outlet's cash and float as last recorded, and whether today's figure is still due; with the notes last
    counted and the commission balance now (last read, plus what the app worked out since), so the next shift opens
    with them filled in.

    A shift runs the day (6 am to 11 pm): today's update is a shift opened today. Without one, or with yesterday's still
    open, the update is due every working day (not Sunday).
    """
    from .commission_learning import balance_now
    today = timezone.localdate()
    session = outlet.sessions.order_by("-opened_at", "-pk").first()
    commission = balance_now(outlet.pk)
    count = {}
    if not session:
        cash = electronic_float = updated = None
    elif session.status == MpesaSession.OPEN:
        (cash, electronic_float), updated = session_balances(session), timezone.localdate(session.opened_at)
    else:
        cash, electronic_float, updated = session.closing_cash_actual, session.closing_float_actual, timezone.localdate(session.closed_at)
        count = getattr(MpesaReconciliation.objects.filter(session=session).first(), "cash_count", None) or {}
    return {"cash": cash, "float": electronic_float, "total": None if cash is None else cash + electronic_float,
            "updated_on": updated,
            "due": today.weekday() != 6 and updated != today, "cash_count": count,
            "commission_balance": commission["value"], "commission_read": commission["read"],
            "commission_worked_out": commission["worked_out"], "commission_paid_out": commission["paid_out"], "commission_unknown": commission["unknown"],
            "open_session": session.pk if session and session.status == MpesaSession.OPEN else None}


def _sees_money(serializer):
    """Whether the person asking sees the agency's money: everyone but an employee, who records transactions only."""
    request = serializer.context.get("request")
    return not (request and is_employee(request.user))


# What an employee sees of a shift: never its money, the commission or what was expected.
SHIFT_MONEY = ("current_cash", "current_float", "opening_cash", "opening_float", "carried_cash", "carried_float", "closing_cash_actual",
               "closing_float_actual", "closing_cash_expected", "closing_float_expected", "opening_commission_balance", "commission_readings",
               "closing_commission_balance", "closing_commission_expected", "opening_cash_count", "opening_difference_reason")


class OutletSerializer(serializers.ModelSerializer):
    money_in_operation = serializers.SerializerMethodField()

    def get_money_in_operation(self, outlet):
        money = money_in_operation(outlet)
        if not _sees_money(self):
            return {key: money[key] for key in ("updated_on", "due", "open_session")}
        return money

    def validate(self, data):
        if self.instance and data.get("active") is False and self.instance.sessions.filter(status=MpesaSession.OPEN).exists():
            raise serializers.ValidationError("Close this outlet's open shift before deactivating it.")
        return data

    class Meta:
        model = MpesaOutlet
        fields = "__all__"
        extra_kwargs = {"store": {"required": False}}

    def create(self, data):
        # Default a new outlet to the branch the user is working in.
        if not data.get("store"):
            from apps.core.models import Store
            request = self.context["request"]
            data["store"] = getattr(request, "store", None) or Store.objects.order_by("created_at", "pk").first()
        return super().create(data)


class TransactionSerializer(serializers.ModelSerializer):
    performed_by_name = serializers.CharField(source="performed_by.get_full_name", read_only=True)

    class Meta:
        model = MpesaTransaction
        fields = "__all__"
        read_only_fields = ["internal_reference", "outlet", "cash_delta", "float_delta", "status", "reversal_of", "performed_by", "occurred_at", "created_at"]

    def to_representation(self, entry):
        data = super().to_representation(entry)
        if not _sees_money(self):
            data = {key: value for key, value in data.items() if "commission" not in key}
        return data


class SessionSerializer(serializers.ModelSerializer):
    current_cash = serializers.SerializerMethodField()
    current_float = serializers.SerializerMethodField()
    operator_name = serializers.CharField(source="operator.get_full_name", read_only=True)

    class Meta:
        model = MpesaSession
        fields = "__all__"

    def to_representation(self, session):
        from .week_shift import check_row, checks_left, due_check, ends_at, overdue
        data = super().to_representation(session)
        due = due_check(session)
        end = ends_at(session)
        # The shift's day ends at 11 pm: after that it is closed before anything more is recorded.
        data["ends_at"], data["overdue"] = end, overdue(session)
        # A surprise money check that has come due: everyone on the desk is asked to count. When the rest fall is never shown.
        data["money_check_due"] = {"id": due.pk, "due_at": due.due_at} if due else None
        if not _sees_money(self):
            return {key: value for key, value in data.items() if key not in SHIFT_MONEY}
        data["money_checks"] = [check_row(check) for check in session.money_checks.filter(counted_at__isnull=False).select_related("counted_by")]
        data["money_checks_left"] = checks_left(session)
        return data

    def get_current_cash(self, obj):
        return session_balances(obj)[0]

    def get_current_float(self, obj):
        return session_balances(obj)[1]


class ReconciliationSerializer(serializers.ModelSerializer):
    class Meta:
        model = MpesaReconciliation
        fields = "__all__"


class OutletViewSet(viewsets.ModelViewSet):
    serializer_class = OutletSerializer
    permission_classes = [HasLinTechPermission]
    queryset = MpesaOutlet.objects.select_related("store")

    def get_permissions(self):
        operation = {"create": "add", "update": "change", "partial_update": "change", "destroy": "delete"}.get(self.action, "view")
        self.permission_required = f"mpesa.{operation}_mpesaoutlet"
        return [HasLinTechPermission()]

    def destroy(self, request, pk=None):
        outlet = self.get_object()
        # Shifts, transactions and commission are the agency's records; they are kept, so the outlet is too.
        if outlet.sessions.exists() or outlet.transactions.exists() or outlet.commissions.exists():
            return Response({"detail": "This outlet has shift history and cannot be deleted. Deactivate it instead."}, status=400)
        outlet.delete()
        return Response(status=204)


class SessionViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = SessionSerializer
    permission_classes = [HasLinTechPermission]
    permission_required = "mpesa.view_mpesasession"
    queryset = MpesaSession.objects.select_related("outlet", "operator", "closed_by").prefetch_related("transactions")

    def get_queryset(self):
        rows = super().get_queryset()
        if is_business_manager(self.request.user):
            return rows
        if is_employee(self.request.user):
            return rows.filter(status=MpesaSession.OPEN)  # the shift the owner opened, never past shifts' money
        return rows.filter(operator=self.request.user)

    def create(self, request):
        if not has_business_permission(request.user, "mpesa.add_mpesasession"):
            return Response({"detail": "M-Pesa session permission required."}, status=403)
        outlet = MpesaOutlet.objects.get(pk=request.data.get("outlet"), active=True)
        if request.data.get("commission") and not has_business_permission(request.user, "mpesa.add_mpesacommissionentry"):
            return Response({"detail": "Commission recording permission required."}, status=403)
        result = open_session(outlet=outlet, operator=request.user, opening_cash=request.data.get("opening_cash"), opening_float=request.data.get("opening_float"), notes=request.data.get("notes", ""), cash_count=request.data.get("cash_count"),
                              difference_reason=request.data.get("difference_reason", ""), commission=request.data.get("commission") or None,
                              commission_balance=request.data.get("commission_balance"))
        return Response(self.get_serializer(result).data, status=201)

    @action(detail=True, methods=["post"], url_path="commission-balance")
    def read_commission(self, request, pk=None):
        """The commission balance read off the agent line now, while the shift is open."""
        if not has_business_permission(request.user, "mpesa.add_mpesatransaction"):
            return Response({"detail": "M-Pesa posting permission required."}, status=403)
        result = record_commission_balance(session=self.get_object(), user=request.user, value=request.data.get("commission_balance"))
        return Response(self.get_serializer(result).data, status=201)

    @action(detail=True, methods=["post"])
    def notes(self, request, pk=None):
        """The notes of a transaction (``transactions`` and ``changes``), or the whole drawer counted (``cash_count``)."""
        from . import notes
        if not has_business_permission(request.user, "mpesa.add_mpesatransaction"):
            return Response({"detail": "M-Pesa posting permission required."}, status=403)
        session = self.get_object()
        if request.data.get("cash_count") is not None:
            notes.recount(session=session, user=request.user, cash_count=request.data["cash_count"])
        else:
            notes.enter(session=session, user=request.user, transactions=request.data.get("transactions"), changes=request.data.get("changes"),
                        accept_difference=request.data.get("accept_difference") is True)
        return Response(notes.state(session, request.user), status=201)

    @action(detail=True, methods=["post"], url_path="money-check")
    def money_check(self, request, pk=None):
        """The owner's count of the cash and float in the middle of the day, compared with the records."""
        if not has_business_permission(request.user, "mpesa.add_mpesatransaction"):
            return Response({"detail": "M-Pesa posting permission required."}, status=403)
        from .week_shift import check_row, count
        check = count(session=self.get_object(), user=request.user, actual_cash=request.data.get("actual_cash"), actual_float=request.data.get("actual_float"),
                      cash_count=request.data.get("cash_count"), reason=request.data.get("reason", ""), check_id=request.data.get("check"))
        return Response(check_row(check, money=not is_employee(request.user)), status=201)

    @action(detail=True, methods=["post"])
    def reconcile(self, request, pk=None):
        if not has_business_permission(request.user, "mpesa.add_mpesareconciliation"):
            return Response({"detail": "M-Pesa reconciliation permission required."}, status=403)
        result = reconcile_session(session=self.get_object(), user=request.user, actual_cash=request.data.get("actual_cash"), actual_float=request.data.get("actual_float"), reason=request.data.get("reason", ""), notes=request.data.get("notes", ""), cash_count=request.data.get("cash_count"),
                                   commission_balance=request.data.get("commission_balance"))
        if is_employee(request.user):
            return Response({"id": result.pk, "session": result.session_id, "closed": True}, status=201)
        return Response(ReconciliationSerializer(result).data, status=201)

    @action(detail=False)
    def past(self, request):
        # Closed shifts that hold records, newest first, each named by when it ran, so a cleared desk's records can be opened again.
        rows = (self.get_queryset().filter(status=MpesaSession.CLOSED).annotate(records=Count("transactions")).filter(records__gt=0)
                .prefetch_related(None).select_related("reconciliation").order_by("-opened_at", "-pk"))
        if is_employee(request.user):
            return Response({"detail": "Past shifts' money and commission are the business owner's to see."}, status=403)
        from .commission_learning import earned, forecast, learn, summary
        from .week_shift import check_row
        rows = rows.prefetch_related("money_checks__counted_by")
        learned = learn() if rows else None
        # Each shift's own commission: what its deposits, withdrawals and airtime earned, worked out like the open shift's.
        results = earned(*learned) if learned else {}
        by_shift = defaultdict(list)
        for outlet_rows in (learned[0].values() if learned else []):
            for row in outlet_rows:
                if row.standing:
                    by_shift[row.session_id].append(row)
        return Response([{"id": s.pk, "outlet": s.outlet.display_name, "month_forecast": forecast(s.closed_at, learned), "operator": s.operator.get_full_name() or s.operator.username,
                          "commission": summary(by_shift[s.pk], results), "runs_until": s.runs_until,
                          "money_checks": [check_row(check) for check in s.money_checks.all()],
                          "opened_at": s.opened_at, "closed_at": s.closed_at, "records": s.records,
                          "opening_cash": s.opening_cash, "opening_float": s.opening_float,
                          "closing_cash": s.closing_cash_actual, "closing_float": s.closing_float_actual,
                          "opening_commission": s.opening_commission_balance, "closing_commission": s.closing_commission_balance,
                          "closing_commission_expected": s.closing_commission_expected,
                          "cash_variance": getattr(getattr(s, "reconciliation", None), "cash_variance", None),
                          "float_variance": getattr(getattr(s, "reconciliation", None), "float_variance", None)} for s in rows])


class TransactionViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = TransactionSerializer
    permission_classes = [HasLinTechPermission]
    permission_required = "mpesa.view_mpesatransaction"
    queryset = MpesaTransaction.objects.select_related("outlet", "session", "performed_by", "reversal_of")

    def get_queryset(self):
        rows = super().get_queryset()
        if self.request.query_params.get("shift") == "open":
            rows = rows.filter(session__status=MpesaSession.OPEN)
        if self.request.query_params.get("session", "").isdigit():
            rows = rows.filter(session_id=self.request.query_params["session"])
        if is_business_manager(self.request.user):
            return rows
        if is_employee(self.request.user):
            return rows.filter(session__status=MpesaSession.OPEN)
        return rows.filter(session__operator=self.request.user)

    def list(self, request):
        """Each deposit, withdrawal and airtime sale with the commission it earned: measured from its reading, or learned."""
        from .commission_learning import earned, learn
        rows = list(self.filter_queryset(self.get_queryset()))
        data = self.get_serializer(rows, many=True).data
        if is_employee(request.user):
            return Response(data)  # what each transaction earned is the owner's to see
        outlet_ids = {row.outlet_id for row in rows if row.transaction_type in ("CUSTOMER_DEPOSIT", "CUSTOMER_WITHDRAWAL", "AIRTIME_SALE")}
        results = earned(*learn(outlet_ids)) if outlet_ids else {}
        from .topup_cost import costs
        paid = costs([row.pk for row in rows if row.transaction_type == "FLOAT_TOPUP"])
        for item in data:
            if item["transaction_type"] == "FLOAT_TOPUP":
                item["transaction_cost"] = paid.get(item["id"])  # what buying the float cost on top of it
            value, source = results.get(item["id"], (None, None))
            item["commission_earned"], item["commission_source"] = value, source
        return Response(data)

    def create(self, request):
        if not has_business_permission(request.user, "mpesa.add_mpesatransaction"):
            return Response({"detail": "M-Pesa posting permission required."}, status=403)
        if request.data.get("transaction_type") == "INVESTMENT":
            return Response({"detail": "Move money to or from an investment on the Investments page."}, status=400)
        if request.data.get("transaction_type") == "COMMISSION":
            return Response({"detail": "Record Safaricom's commission on the Commission page."}, status=400)
        if request.data.get("transaction_type") == "EXPENSE":
            return Response({"detail": "Record a cost paid from the agency on the Expenses page."}, status=400)
        session = MpesaSession.objects.get(pk=request.data.get("session"))
        entry, created = post_transaction(session=session, transaction_type=request.data.get("transaction_type"), transaction_amount=request.data.get("amount"), user=request.user, idempotency_key=request.data.get("idempotency_key"), provider_reference=request.data.get("provider_reference"), customer_reference=request.data.get("customer_reference", ""), notes=request.data.get("notes", ""), cash_delta=request.data.get("cash_delta"), float_delta=request.data.get("float_delta"),
            customer_name=request.data.get("customer_name", ""), customer_phone=request.data.get("customer_phone", ""), customer_id_number=request.data.get("customer_id_number", ""), paid_by=request.data.get("paid_by", ""),
            commission_balance=request.data.get("commission_balance"), return_from=request.data.get("return_from", ""),
            already_in_float=request.data.get("already_in_float", False), transaction_cost=request.data.get("transaction_cost"))
        return Response(self.get_serializer(entry).data, status=201 if created else 200)

    @action(detail=False, methods=["get"], url_path="commission-advice")
    def commission_advice(self, request):
        """Whether the form should ask for the commission balance after this transaction, or already knows its commission."""
        from .commission_learning import advice
        if is_employee(request.user):
            return Response({"detail": "The commission is the business owner's to see."}, status=403)
        session = MpesaSession.objects.filter(pk=request.query_params.get("session") or 0).first()
        try:
            value = Decimal(str(request.query_params.get("amount") or "")).quantize(Decimal("0.01"))
        except Exception:
            value = None
        if not session or value is None or value <= 0:
            return Response({"earned": None, "ask": True, "reason": "new"})
        return Response(advice(session.outlet_id, request.query_params.get("type", ""), value))

    @action(detail=True, methods=["post"])
    def reference(self, request, pk=None):
        if not has_business_permission(request.user, "mpesa.add_mpesatransaction"):
            return Response({"detail": "M-Pesa posting permission required."}, status=403)
        entry = add_provider_reference(entry=self.get_object(), reference=request.data.get("provider_reference"), user=request.user)
        return Response(self.get_serializer(entry).data)

    @action(detail=True, methods=["post"])
    def correct(self, request, pk=None):
        if not has_business_permission(request.user, "mpesa.reverse_mpesa_transaction"):
            return Response({"detail": "Only a manager or owner can correct an M-Pesa transaction."}, status=403)
        data = request.data
        entry = correct_transaction(original=self.get_object(), user=request.user, key=str(data.get("idempotency_key") or ""), reason=str(data.get("reason") or ""),
                                    amount=data.get("amount"), customer_phone=data.get("customer_phone"), customer_id_number=data.get("customer_id_number"),
                                    provider_reference=data.get("provider_reference"), paid_by=data.get("paid_by"),
                                    commission_balance=data.get("commission_balance"), transaction_cost=data.get("transaction_cost"))
        return Response(self.get_serializer(entry).data, status=201)

    @action(detail=True, methods=["post"])
    def reverse(self, request, pk=None):
        if not has_business_permission(request.user, "mpesa.reverse_mpesa_transaction"):
            return Response({"detail": "M-Pesa reversal permission required."}, status=403)
        original = self.get_object()
        commission = getattr(original, "commission", None)
        if commission:
            # Commission paid into the float or cash: undo the whole commission, so its income comes out of the books too.
            if not has_business_permission(request.user, "accounting.reverse_cashentry"):
                return Response({"detail": "Permission to correct the books is required to undo commission."}, status=403)
            from .commission import undo
            undo(entry=commission, user=request.user, reason=str(request.data.get("reason") or ""))
            original.refresh_from_db()
            return Response(self.get_serializer(original.reversal).data, status=201)
        entry, created = reverse_transaction(original=original, user=request.user, idempotency_key=request.data.get("idempotency_key"), reason=request.data.get("reason", ""))
        return Response(self.get_serializer(entry).data, status=201 if created else 200)


class ReconciliationViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = ReconciliationSerializer
    permission_classes = [HasLinTechPermission]
    permission_required = "mpesa.view_mpesareconciliation"
    queryset = MpesaReconciliation.objects.select_related("session", "operator", "reviewed_by")


def commission_row(entry):
    return {"id": entry.pk, "outlet": entry.outlet_id, "outlet_name": entry.outlet.display_name, "period": entry.period,
            "month": entry.period.strftime("%B %Y"), "amount": entry.amount, "reference": entry.reference,
            "settlement_method": entry.settlement_method, "paid_on": timezone.localtime(entry.recognized_at).date(), "earned_on": entry.earned_on,
            "notes": entry.notes, "recorded_by": (entry.recorded_by.get_full_name() or entry.recorded_by.username) if entry.recorded_by_id else "",
            "reversed_at": entry.reversed_at, "reverse_reason": entry.reverse_reason}


def opening_shifts(outlet, opening_room):
    """Recent shifts that opened with more float than the shift before closed with: commission paid in between can be recorded against them."""
    rows = []
    for shift in outlet.sessions.order_by("-opened_at", "-pk")[:10]:
        room = opening_room(shift)
        if room > 0:
            rows.append({"id": shift.pk, "opened_on": timezone.localtime(shift.opened_at).date(), "opening_float": shift.opening_float,
                         "carried_float": shift.carried_float, "room": room})
    return rows


def commission_estimates(months=6):
    """The last few months' commission as the app works it out from the readings, next to what Safaricom paid for each
    month and the difference, newest first. The current month is the forecast to its end. A paid month carries the
    check: why the two differ and what to do (commission_check.py)."""
    from .commission_check import check
    from .commission_learning import forecast, learn
    learned = learn()
    first = timezone.localdate().replace(day=1)
    starts = [first]
    while len(starts) < months:
        starts.append((starts[-1] - timedelta(days=1)).replace(day=1))
    paid = {row["period"]: row["v"] for row in MpesaCommissionEntry.objects.filter(reversed_at__isnull=True, period__in=starts)
            .values("period").annotate(v=Sum("amount"))}
    rows = []
    for begin in starts:
        following = (begin + timedelta(days=32)).replace(day=1)
        moment = timezone.now() if begin == first else timezone.make_aware(datetime.combine(following - timedelta(days=1), time(23, 59, 59)))
        result = forecast(moment, learned)
        if not result["transactions"] and begin not in paid:
            continue  # nothing recorded for that month: nothing to compare
        expected = result["forecast"]
        rows.append({"month": begin, "label": begin.strftime("%B %Y"), "current": begin == first, "earned": result["so_far"], "expected": expected,
                     "unknown": result["unknown"], "paid": paid.get(begin), "difference": None if paid.get(begin) is None else paid[begin] - expected,
                     "check": check(begin, paid.get(begin), learned)})
    return rows


class CommissionInput(serializers.Serializer):
    outlet = serializers.IntegerField()
    period = serializers.DateField()
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))
    reference = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    settlement_method = serializers.CharField(max_length=40)
    paid_on = serializers.DateField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    session_id = serializers.IntegerField(required=False, allow_null=True)
    idempotency_key = serializers.CharField(max_length=90)
    spent = serializers.ListField(child=serializers.DictField(), required=False, default=list, max_length=20)


class CommissionViewSet(viewsets.ReadOnlyModelViewSet):
    """Safaricom's monthly commission: recorded when paid, counted in the month it was earned (see commission.py)."""
    permission_classes = [HasLinTechPermission]
    permission_required = "mpesa.view_mpesacommissionentry"
    queryset = MpesaCommissionEntry.objects.select_related("outlet", "recorded_by").order_by("-period", "-recognized_at", "-pk")

    def list(self, request):
        from .commission import PLACES, due_month, monthly_profit, opening_room
        from .commission_learning import CHECK_RUN, state_now
        from .commission_shared import tariff

        def rates_check():
            state = state_now(tariff())
            return {"mode": state["mode"], "reason": state["reason"], "confirmed": state["confirmed"], "matched": state["matched"], "needed": CHECK_RUN}
        from .commission_learning import forecast, learn
        from .commission_check import payout_share
        due = due_month()
        rows = monthly_profit()
        estimates = commission_estimates()
        # Safaricom has paid the same share of the app's figure for months: the month in progress is expected to be paid that share too.
        share, month = payout_share(estimates), forecast()
        if share is not None:
            month = {**month, "payout_share": share, "expected_paid": (month["forecast"] * share).quantize(Decimal("0.01"))}
        return Response({"entries": [commission_row(e) for e in self.get_queryset()[:60]],
                         "months": [{**row, "label": row["month"].strftime("%B %Y")} for row in rows],
                         "totals": {key: sum((row[key] for row in rows), Decimal("0")) for key in ["commission", "expenses", "profit"]},
                         "due_month": due, "due_label": due.strftime("%B %Y") if due else None, "places": PLACES,
                         "outlets": [{"id": o.pk, "name": o.display_name, "open_session": o.sessions.filter(status=MpesaSession.OPEN).values_list("pk", flat=True).first(),
                                      "opening_shifts": opening_shifts(o, opening_room)} for o in MpesaOutlet.objects.all()],
                         "estimates": estimates, "learned": learn()[2].bands(), "forecast": month, "rates_check": rates_check(),
                         "payout_share": share})

    @action(detail=False)
    def due(self, request):
        # For the dashboard nudge, which works without the protected pages password: the month only, no amounts.
        from .commission import due_month
        due = due_month()
        return Response({"due_label": due.strftime("%B %Y") if due else None})

    def retrieve(self, request, pk=None):
        return Response(commission_row(self.get_object()))

    def create(self, request):
        if not has_business_permission(request.user, "mpesa.add_mpesacommissionentry"):
            return Response({"detail": "Commission recording permission required."}, status=403)
        if request.data.get("spent") and not has_business_permission(request.user, "accounting.add_expense"):
            return Response({"detail": "Recording what the commission was spent on needs permission to record money spent."}, status=403)
        form = CommissionInput(data=request.data)
        form.is_valid(raise_exception=True)
        d = form.validated_data
        from .commission import record
        entry = record(outlet=d["outlet"], user=request.user, period=d["period"], amount=d["amount"], reference=d["reference"],
                       settlement=d["settlement_method"], key=d["idempotency_key"], paid_on=d.get("paid_on"), notes=d["notes"],
                       session_id=d.get("session_id"), spent=d["spent"])
        return Response(commission_row(entry), status=201)

    @action(detail=True, methods=["post"])
    def undo(self, request, pk=None):
        if not has_business_permission(request.user, "accounting.reverse_cashentry"):
            return Response({"detail": "Permission to correct the books is required."}, status=403)
        from .commission import undo
        return Response(commission_row(undo(entry=self.get_object(), user=request.user, reason=str(request.data.get("reason") or ""))))


@api_view(["GET"])
@permission_classes([HasLinTechPermission])
def dashboard(request):
    if not has_business_permission(request.user, "mpesa.view_mpesasession"):
        return Response({"detail": "M-Pesa agency access required."}, status=403)
    today = timezone.localdate()
    sessions = MpesaSession.objects.filter(status="OPEN")
    if not (is_business_manager(request.user) or is_employee(request.user)):
        sessions = sessions.filter(operator=request.user)
    session = sessions.select_related("outlet", "operator").prefetch_related("transactions").first()
    cash, electronic_float = session_balances(session) if session else (0, 0)
    # The desk shows the open shift only: closing a shift starts the next one from zero. Closed shifts'
    # transactions are kept for reconciliation and the books; they are just not counted here.
    entries = session.transactions.all() if session else MpesaTransaction.objects.none()
    # A reversed transaction and its reversal cancel out: neither is counted.
    entries = entries.exclude(transaction_type="REVERSAL").filter(reversal__isnull=True)
    deposits = entries.filter(transaction_type="CUSTOMER_DEPOSIT").aggregate(value=Sum("amount"))["value"] or 0
    withdrawals = entries.filter(transaction_type="CUSTOMER_WITHDRAWAL").aggregate(value=Sum("amount"))["value"] or 0
    airtime = entries.filter(transaction_type="AIRTIME_SALE").aggregate(value=Sum("amount"))["value"] or 0
    commission = MpesaCommissionEntry.objects.filter(recognized_at__date=today).aggregate(value=Sum("amount"))["value"] or 0
    # Deposits, withdrawals, airtime paid in cash and float bought with cash only swap cash for float, so this total
    # stays put; cash brought in (rebalance), manager adjustments and airtime paid to another number change it.
    # Only the agency's own money, even with one drawer: the shop's and cyber's money is on their own pages.
    in_operation = {"total": cash + electronic_float, "opening": (session.opening_cash + session.opening_float) if session else 0}
    from .commission_learning import balance_now, for_shift, forecast
    from .notes import state as notes_state
    from .services import agency_sources, owed_rows
    if is_employee(request.user):
        # An employee records the shift's customer transactions; the agency's money, its commission, topping up the
        # float or bringing in cash are the owner's.
        return Response({"employee": True,
                         "session": SessionSerializer(session, context={"request": request}).data if session else None,
                         "drawer": notes_state(session, request.user) if session else None,
                         "transaction_count": entries.count()})
    return Response({"drawer": notes_state(session, request.user) if session else None, "sources": agency_sources(), "owed_to_parts": owed_rows(), "commission_shift": for_shift(session) if session else None, "commission_balance_now": balance_now(session.outlet_id) if session else None, "commission_month": forecast(), "in_operation": in_operation, "session": SessionSerializer(session).data if session else None, "cash": cash, "float": electronic_float, "deposits": deposits, "withdrawals": withdrawals, "airtime": airtime, "transaction_count": entries.count(), "commission": commission, "principal_revenue": 0, "transaction_volume": deposits + withdrawals})


def _can_report(request):
    # The report lists every customer's phone and ID number, so it is for owners and managers.
    return has_business_permission(request.user, "mpesa.view_mpesareconciliation") and is_business_manager(request.user)


@api_view(["GET"])
@permission_classes([HasLinTechPermission])
def agency_analysis(request):
    """The agency's last working days, busiest hours, transaction sizes and commission by kind (analysis.py)."""
    if not has_business_permission(request.user, "mpesa.view_mpesasession") or is_employee(request.user):
        return Response({"detail": "M-Pesa agency access required."}, status=403)
    from .analysis import analysis
    days = request.query_params.get("days", "30")
    return Response(analysis(days=min(120, max(7, int(days))) if days.isdigit() else 30))


@api_view(["GET"])
@permission_classes([HasLinTechPermission])
def report_months(request):
    """Ended months with agency activity; the newest is the one whose report is due."""
    from .monthly_report import completed_months
    if not _can_report(request):
        return Response({"detail": "Only an owner or manager can generate M-Pesa reports."}, status=403)
    return Response(completed_months())


@api_view(["GET"])
@permission_classes([HasLinTechPermission])
def monthly_report(request):
    from django.http import HttpResponse
    from apps.core.models import AuditLog
    from .monthly_report import month_data, render_pdf
    if not _can_report(request):
        return Response({"detail": "Only an owner or manager can generate M-Pesa reports."}, status=403)
    month = request.query_params.get("month", "")
    pdf = render_pdf(month_data(month), request.organization)
    AuditLog.objects.create(action="MPESA_MONTHLY_REPORT", object_type="MpesaReport", object_id=month, user=request.user,
                            after={"month": month})
    response = HttpResponse(pdf, content_type="application/pdf")
    from apps.core.letterhead import file_name
    response["Content-Disposition"] = f'attachment; filename="{file_name(request.organization, f"mpesa-report-{month}.pdf")}"'
    return response


@api_view(["GET"])
@permission_classes([HasLinTechPermission])
def customer_lookup(request):
    """A returning depositor's ID number from their last deposit, so the operator only types the phone number."""
    from rest_framework.exceptions import ValidationError
    from .services import normalise_phone
    if not has_business_permission(request.user, "mpesa.add_mpesatransaction"):
        return Response({"detail": "M-Pesa posting permission required."}, status=403)
    try:
        phone = normalise_phone(request.query_params.get("phone"))
    except ValidationError:
        return Response({"found": False})
    rows = MpesaTransaction.objects.filter(customer_phone=phone).exclude(customer_id_number="")
    last = rows.order_by("-occurred_at", "-pk").first()
    if not last:
        return Response({"found": False, "phone": phone})
    return Response({"found": True, "phone": phone, "id_number": last.customer_id_number, "visits": rows.count(), "last_seen": last.occurred_at})
