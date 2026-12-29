"""Investments page: accounts such as an MMF, money put in and taken out, interest from statements, and corrections."""
from decimal import Decimal
from django.db import transaction
from django.utils import timezone
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView
from apps.core.permissions import HasLinTechPermission
from apps.tenancy.permissions import has_business_permission
from . import fund_check, fund_rates
from .investment_interest import (current_rate, day_by_day, due, earnings, estimate, first_rate, month_label, month_of, rate_now, record_month,
                                  statement_checks)
from apps.mpesa.commission import kept_in_agency
from .investments import CAPITAL, KINDS, SOURCES, TAKEN_BY_OWNER, take_for_owner, business_money_in, business_split, invest_sold, set_holder, split, transfer, business_sources, business_places, claim, into_agency_float, kind_row, move, open_investment, record_statement, remove, settle_books, shares, switch_half, totals, undo, value
from .models import Investment, InvestmentMovement


from .business_statement import business_statement, purpose


def _require(request, permission):
    if not has_business_permission(request.user, permission):
        raise PermissionDenied()


def _name(user):
    return (user.get_full_name() or user.username) if user else ""


def _rate(rate):
    return {"month": rate.month, "label": month_label(rate.month), "annual_rate": rate.annual_rate, "statement_balance": rate.statement_balance,
            "recorded_on": rate.recorded_on, "recorded_by": _name(rate.created_by) or ("Automatic" if rate.automatic else ""),
            "note": rate.note, "automatic": rate.automatic}


def _earning(investment, guess):
    """What the money earns at today's rate: on the estimated value today when there is one, else the recorded value."""
    rate = rate_now(investment)
    balance = guess["value"] if guess else value(investment)
    if rate is None or balance <= 0:
        return None
    return {**earnings(balance, rate, investment.tax_rate), "estimated_balance": bool(guess)}


def investment_row(investment):
    sums = totals(investment)
    latest = current_rate(investment)
    guess = estimate(investment)
    share = shares(investment)
    return {"id": investment.pk, "name": investment.name, "account_number": investment.account_number, "notes": investment.notes,
            "holder": investment.holder, "fund_check": fund_check.status(investment),
            "value": value(investment), "put_in": sums["DEPOSIT"], "taken_out": sums["WITHDRAWAL"], "interest": sums["INTEREST"],
            "fees": sums["FEE"],
            # Whose the money is: shop_* the business's (put in less taken back, and all the interest less fees: in the books
            # as its money in investments), owner_* the owner's own (never in the books).
            "from_shop": share["shop"], "from_owner": share["owner"], "invested": share["shop"] + share["owner"],
            "shop_interest": share["shop_interest"], "owner_interest": share["owner_interest"],
            "shop_value": share["shop_value"], "owner_value": share["owner_value"], "sources": business_sources(investment), "tax_rate": investment.tax_rate, "kind": kind_row(investment.kind),
            "current_rate": _rate(latest) if latest else None, "check_due": due(investment), "estimate": guess,
            "fund": fund_rates.summary(investment.fund), "earning": _earning(investment, guess), "daily": day_by_day(investment), "statements": statement_checks(investment),
            "rates": [_rate(r) for r in investment.rates.select_related("created_by").order_by("-month")[:12]],
            "movements": [{"id": m.pk, "kind": m.kind, "amount": m.amount, "business_amount": m.business_amount, "whose": m.whose, "occurred_on": m.occurred_on, "source": m.source,
                           "reference": m.reference, "note": m.note, "statement_balance": m.statement_balance,
                           "recorded_by": _name(m.created_by), "reversed_at": m.reversed_at, "reverse_reason": m.reverse_reason,
                           "purchase": _purchase(m.purchase) if m.purchase_id else None,
                           "switch": switch_half(m), "speed": m.speed, "charge_of": m.charge_of_id,
                           "transfer": m.idempotency_key.startswith("transfer:")}
                          for m in investment.movements.select_related("created_by", "purchase__receipt", "purchase__supplier")
                          .order_by("-occurred_on", "-pk")]}


def _purchase(purchase):
    return {"id": purchase.pk, "receipt_number": purchase.receipt.receipt_number, "supplier": purchase.supplier.name if purchase.supplier_id else ""}


class InvestmentInput(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    account_number = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    tax_rate = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=Decimal("0"), max_value=Decimal("100"), required=False, default=Decimal("15"))
    annual_rate = serializers.DecimalField(max_digits=6, decimal_places=3, min_value=Decimal("0"), max_value=Decimal("100"), required=False, allow_null=True)
    # A fund whose published rate the app follows; left out, it is guessed from the name ("CIC MMF"); "" means typed in.
    fund = serializers.ChoiceField(choices=["", *fund_rates.FUNDS], required=False, allow_null=True, allow_blank=True)
    kind = serializers.ChoiceField(choices=sorted(KINDS), required=False, default="MMF")
    # Whose account: BUSINESS (its money waits to buy stock again) or OWN (the owner's: the profit taken goes here).
    holder = serializers.ChoiceField(choices=[Investment.BUSINESS, Investment.OWN], required=False, default=Investment.BUSINESS)


def business_breakdown(rows):
    """Where the business's money in its investments came from: each part's money (the shop's, the services', the
    M-Pesa agency's and M-KOPA's commission), its cost of goods and profit, and what made it; then the interest the
    investments earned. The lines add up to the business's money (see money_sources.breakdown)."""
    from .investments import business_split, parts_in_investments
    from .money_sources import breakdown
    result = breakdown(parts_in_investments(), sum((r["shop_interest"] for r in rows), Decimal("0")),
                       cost_total=business_split()["in_investments"]["cost"])
    shop = next((p for p in result["parts"] if p["unit"] == "SHOP"), None)
    # Kept for older pages: the shop's split on its own.
    result.update(shop_cost=shop and shop["cost"], shop_profit=shop and shop["profit"], shop_margin=shop and shop["margin"])
    return result


ORDER = ["SHOP", "CYBER", "MPESA", "MKOPA"]


def _sum(rows, period):
    return sum((r["earning"][period]["net"] for r in rows if r["earning"]), Decimal("0"))


class BusinessStatementView(APIView):
    """The business's accounts month by month: what came in, where every shilling that left went, and the profit."""
    permission_classes = [HasLinTechPermission]
    permission_required = "accounting.view_investment"

    def get(self, request):
        return Response(business_statement())


class InvestmentsView(APIView):
    permission_classes = [HasLinTechPermission]
    permission_required = "accounting.view_investment"

    def get(self, request):
        settle_books()
        rows = [investment_row(i) for i in Investment.objects.filter(removed_at__isnull=True).prefetch_related("movements")]
        each = business_places()
        in_places = sum((row["expected"] for row in each), Decimal("0"))
        to_spend = sum((row["to_spend"] for row in each), Decimal("0"))
        from apps.tenancy.permissions import has_business_permission
        from .net_worth import business_worth
        whole = has_business_permission(request.user, "accounting.view_moneycheck")
        commission = kept_in_agency()
        shop_value = sum((r["shop_value"] for r in rows), Decimal("0"))
        kept = sum((row["amount"] for row in commission), Decimal("0"))
        return Response({"investments": rows,
                         # The business's money invested or that can be invested (owner 2026-12-02): in its investments, in
                         # its drawer, till and bank, and the M-Pesa commission still in the agency. Money taken out to
                         # spend is already out, so it is not in the total (owner 2026-12-22), only said beside it. The agency's own cash
                         # and float run the agency and cannot be invested, so they show on the dashboard only.
                         "business_money_to_invest": {"total": shop_value + in_places - to_spend + kept, "in_investments": shop_value,
                                                      "in_places": in_places - to_spend, "to_spend": to_spend, "commission": kept} if whole else None,
                         # What the business is worth, in its own card: its stock, what the M-Pesa agency holds, its money
                         # and what it is owed, less what it owes (the dashboard's figure).
                         "business_worth": business_worth() if whole and has_business_permission(request.user, "accounting.view_profit") else None,
                         # The business's money the app expects in its drawer, till, bank and other money, not in investments.
                         "business_in_places": in_places,
                         # The part of it taken out of an investment to spend and not spent yet: never waiting to be invested.
                         "to_spend": to_spend,
                         "business_places": each,
                         # The same money split into what the goods cost (for the business's account) and the profit (for yours).
                         "not_invested_split": split(),
                         # Commission kept in the M-Pesa agency's float or drawer: profit not invested yet either.
                         "agency_commission": commission,
                         # All the business's money split the same way, and the part of it kept in investments.
                         "business_money_split": business_split(),
                         "from_shop": sum((r["from_shop"] for r in rows), Decimal("0")),
                         "from_owner": sum((r["from_owner"] for r in rows), Decimal("0")),
                         "invested": sum((r["invested"] for r in rows), Decimal("0")),
                         "shop_value": sum((r["shop_value"] for r in rows), Decimal("0")),
                         "owner_value": sum((r["owner_value"] for r in rows), Decimal("0")),
                         "shop_interest": sum((r["shop_interest"] for r in rows), Decimal("0")),
                         "owner_interest": sum((r["owner_interest"] for r in rows), Decimal("0")),
                         "total_value": sum((r["value"] for r in rows), Decimal("0")),
                         # What it is all worth today: the recorded value plus the interest estimated since each statement.
                         "worth_today": sum((r["estimate"]["value"] if r["estimate"] else r["value"] for r in rows), Decimal("0")),
                         "interest_earned": sum((r["interest"] - r["fees"] for r in rows), Decimal("0")),
                         "estimated_interest": sum((r["estimate"]["net"] for r in rows if r["estimate"]), Decimal("0")),
                         "earning": {period: _sum(rows, period) for period in ("day", "month", "year")},
                         # Funds the app can follow, with the rate each publishes now when one is known.
                         "funds": [{"code": code, "name": fund["name"], "short": fund["short"], "kind": kind_row("MMF"),
                                    "annual_rate": (fund_rates.latest(code).annual_rate if fund_rates.latest(code) else None)}
                                   for code, fund in fund_rates.FUNDS.items()],
                         "kinds": [kind_row(code) for code in KINDS],
                         # Checks against each fund's own app: whether a surprise one is due now (never when the next
                         # falls), and those made.
                         "fund_checks": [{"code": code, "short": fund_rates.FUNDS[code]["short"], "surprise": fund_check.surprise_due(code),
                                          "history": fund_check.history(code)}
                                         for code in sorted({r["fund"]["code"] for r in rows if r["fund"]})],
                         "business_breakdown": business_breakdown(rows),
                         "this_month": month_label(timezone.localdate())})

    def post(self, request):
        _require(request, "accounting.add_investment")
        form = InvestmentInput(data=request.data)
        form.is_valid(raise_exception=True)
        d = form.validated_data
        rate = d.pop("annual_rate", None)
        fund = d.pop("fund", None)
        with transaction.atomic():
            investment = open_investment(user=request.user, **d)
            fund = fund_rates.guess_fund(investment.name) if fund is None else fund
            if fund:
                fund_rates.link(investment=investment, user=request.user, fund=fund)
                if fund_rates.due(fund):
                    # The fund's rate is not known yet (or is old): look it up now, so the account starts with it.
                    transaction.on_commit(lambda: fund_rates.start_refresh(fund))
            if rate is not None and not (fund and fund_rates.latest(fund)):
                first_rate(investment=investment, user=request.user, annual_rate=rate)
        return Response(investment_row(investment), status=201)


class MoveInput(serializers.Serializer):
    kind = serializers.ChoiceField(choices=["DEPOSIT", "WITHDRAWAL"])
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))
    source = serializers.ChoiceField(choices=sorted(SOURCES | {CAPITAL, TAKEN_BY_OWNER}), required=False, default="OWNER")  # BUSINESS, OWNER, CAPITAL (own money put into the business) or TAKEN (the business's money taken out for the owner)
    # AGENCY_FLOAT only for money taken out: it tops up the M-Pesa agency's float at once, through the open shift.
    place = serializers.ChoiceField(choices=["CASH", "MPESA", "BANK", "OTHER", "AGENCY_FLOAT"], required=False, allow_null=True)
    unit = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    occurred_on = serializers.DateField(required=False, allow_null=True)
    reference = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    note = serializers.CharField(required=False, allow_blank=True, default="")
    session_id = serializers.IntegerField(required=False, allow_null=True)
    # Money taken out: STANDARD (to the bank, free), PHONE (standard, to the mobile phone) or INSTANT, the last two with
    # their charge (CIC's 13 and 100 when not given).
    speed = serializers.ChoiceField(choices=["", "STANDARD", "PHONE", "INSTANT"], required=False, default="")
    charge = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0"), required=False, allow_null=True)
    # Money put in: the amount includes everything sold and not invested yet (the business's money), whichever account.
    with_business = serializers.BooleanField(required=False, default=False)
    # Only this much of it was sent: the rest is still in the drawer, till or bank.
    rest_stays = serializers.BooleanField(required=False, default=False)
    idempotency_key = serializers.CharField(max_length=100)


class InvestmentMoveView(APIView):
    permission_classes = [HasLinTechPermission]
    permission_required = "accounting.add_investmentmovement"

    def post(self, request, pk):
        form = MoveInput(data=request.data)
        form.is_valid(raise_exception=True)
        d = form.validated_data
        investment = get_object_or_404(Investment, pk=pk)
        if d["kind"] == "WITHDRAWAL" and (d["source"] in (TAKEN_BY_OWNER, "BUSINESS")):
            d["note"] = purpose(d["note"])
        if d["source"] == TAKEN_BY_OWNER:
            if d["kind"] != "WITHDRAWAL":
                raise serializers.ValidationError({"source": "Only money taken out can be taken for yourself."})
            take_for_owner(investment=investment, user=request.user, amount=d["amount"], key=d["idempotency_key"], occurred_on=d.get("occurred_on"),
                           reference=d["reference"], note=d["note"], speed=d["speed"], charge=d.get("charge"))
            return Response(investment_row(Investment.objects.get(pk=pk)), status=201)
        if d["kind"] == "WITHDRAWAL" and d.get("place") == "AGENCY_FLOAT":
            into_agency_float(investment=investment, user=request.user, amount=d["amount"], source=d["source"], key=d["idempotency_key"],
                              occurred_on=d.get("occurred_on"), reference=d["reference"], note=d["note"], speed=d["speed"], charge=d.get("charge"))
            return Response(investment_row(Investment.objects.get(pk=pk)), status=201)
        move(investment=investment, user=request.user, kind=d["kind"], amount=d["amount"], source=d["source"], place=d.get("place"),
             unit=d["unit"] or None, key=d["idempotency_key"],
             occurred_on=d.get("occurred_on"), reference=d["reference"], note=d["note"], session_id=d.get("session_id"),
             speed=d["speed"], charge=d.get("charge"), with_business=d["with_business"], rest_stays=d["rest_stays"])
        return Response(investment_row(Investment.objects.get(pk=pk)), status=201)


class StatementInput(serializers.Serializer):
    balance = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0"), required=False, allow_null=True)
    interest = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, allow_null=True)
    occurred_on = serializers.DateField(required=False, allow_null=True)
    note = serializers.CharField(required=False, allow_blank=True, default="")
    idempotency_key = serializers.CharField(max_length=100)


class InvestmentStatementView(APIView):
    permission_classes = [HasLinTechPermission]
    permission_required = "accounting.add_investmentmovement"

    def post(self, request, pk):
        form = StatementInput(data=request.data)
        form.is_valid(raise_exception=True)
        d = form.validated_data
        investment = get_object_or_404(Investment, pk=pk)
        record_statement(investment=investment, user=request.user, balance=d.get("balance"), interest=d.get("interest"), key=d["idempotency_key"],
                         occurred_on=d.get("occurred_on"), note=d["note"])
        return Response(investment_row(Investment.objects.get(pk=pk)), status=201)


class FundCheckInput(serializers.Serializer):
    balances = serializers.DictField(child=serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0")))
    preview = serializers.BooleanField(required=False, default=False)
    recorded = serializers.DictField(child=serializers.DecimalField(max_digits=14, decimal_places=2), required=False, default=dict)
    moved = serializers.BooleanField(required=False, default=True)
    answers = serializers.DictField(child=serializers.CharField(max_length=10), required=False, default=dict)
    occurred_on = serializers.DateField(required=False, allow_null=True)
    leave = serializers.BooleanField(required=False, default=False)
    explanation = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")
    idempotency_key = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")


class InvestmentFundCheckView(APIView):
    """What the fund's own app (e.g. CIC's) shows for each account, beside the app's records. preview=true only compares;
    otherwise each difference is recorded as what the owner says it was, so every account ends as the fund shows it."""
    permission_classes = [HasLinTechPermission]
    permission_required = "accounting.add_investmentmovement"

    def post(self, request, pk):
        form = FundCheckInput(data=request.data)
        form.is_valid(raise_exception=True)
        d = form.validated_data
        investment = get_object_or_404(Investment, pk=pk)
        if d["preview"]:
            return Response(fund_check.compare(investment, d["balances"]))
        if not d["idempotency_key"]:
            return Response({"idempotency_key": ["This field is required."]}, status=400)
        return Response(fund_check.settle(investment=investment, balances=d["balances"], recorded=d["recorded"], user=request.user,
                                          key=d["idempotency_key"], moved=d["moved"], answers=d["answers"],
                                          occurred_on=d.get("occurred_on"), leave=d["leave"], explanation=d["explanation"]), status=201)


class InvestmentUndoView(APIView):
    permission_classes = [HasLinTechPermission]
    permission_required = "accounting.add_investmentmovement"

    def post(self, request, pk):
        movement = undo(movement=get_object_or_404(InvestmentMovement, pk=pk), user=request.user, reason=str(request.data.get("reason") or ""))
        return Response(investment_row(movement.investment))


class InvestmentClaimView(APIView):
    """Money recorded as the owner's own that was really the business's: from which place, and how much of it."""
    permission_classes = [HasLinTechPermission]
    permission_required = "accounting.add_investmentmovement"

    def post(self, request, pk):
        movement = claim(movement=get_object_or_404(InvestmentMovement, pk=pk), user=request.user, place=request.data.get("place"),
                         amount=request.data.get("amount"), note=str(request.data.get("note") or ""))
        return Response(investment_row(movement.investment))


class InvestmentBusinessMoneyView(APIView):
    """The business's money put into the investment: how much from each place, each a real deposit."""
    permission_classes = [HasLinTechPermission]
    permission_required = "accounting.add_investmentmovement"

    def post(self, request, pk):
        amounts = request.data.get("amounts")
        key = str(request.data.get("idempotency_key") or "")[:60]
        if not isinstance(amounts, dict) or not key:
            return Response({"detail": "Enter how much of the business's money you put in from each place."}, status=400)
        occurred = request.data.get("occurred_on") or None
        from datetime import date
        try:
            occurred = date.fromisoformat(occurred) if occurred else None
        except ValueError:
            return Response({"detail": "Enter the date as YYYY-MM-DD."}, status=400)
        investment = get_object_or_404(Investment, pk=pk)
        business_money_in(investment=investment, user=request.user, amounts=amounts, key=key, occurred_on=occurred)
        return Response(investment_row(Investment.objects.get(pk=pk)), status=201)


class InvestmentRemoveView(APIView):
    """An investment account recorded by mistake: everything in it is undone and it no longer shows."""
    permission_classes = [HasLinTechPermission]
    permission_required = "accounting.reverse_cashentry"

    def post(self, request, pk):
        _require(request, "accounting.add_investment")
        remove(investment=get_object_or_404(Investment, pk=pk), user=request.user, reason=str(request.data.get("reason") or ""))
        return Response(status=204)


class MonthlyInput(serializers.Serializer):
    annual_rate = serializers.DecimalField(max_digits=6, decimal_places=3, min_value=Decimal("0"), max_value=Decimal("100"))
    balance = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0"), required=False, allow_null=True)
    note = serializers.CharField(required=False, allow_blank=True, default="")
    idempotency_key = serializers.CharField(max_length=100)


class InvestmentMonthlyView(APIView):
    """This month's check: the rate the fund quotes now and, if known, its balance."""
    permission_classes = [HasLinTechPermission]
    permission_required = "accounting.add_investmentmovement"

    def post(self, request, pk):
        form = MonthlyInput(data=request.data)
        form.is_valid(raise_exception=True)
        d = form.validated_data
        investment = get_object_or_404(Investment, pk=pk)
        record_month(investment=investment, user=request.user, annual_rate=d["annual_rate"], balance=d.get("balance"),
                     key=d["idempotency_key"], note=d["note"])
        return Response(investment_row(Investment.objects.get(pk=pk)), status=201)


class InvestmentReminderView(APIView):
    """Investments whose monthly check is due, and M-Pesa commission not invested yet, for the reminder on the dashboard."""
    permission_classes = [HasLinTechPermission]
    permission_required = "accounting.view_investment"

    def get(self, request):
        today = timezone.localdate()
        checks = []
        followed = list(Investment.objects.filter(removed_at__isnull=True).exclude(fund=""))
        surprise = {code: fund_check.surprise_due(code) for code in {account.fund for account in followed}}
        for account in followed:
            state = fund_check.status(account)
            if state["gap"] or state["waiting"] or surprise[account.fund]:
                checks.append({"id": account.pk, "name": account.name, "gap": state["gap"], "surprise": surprise[account.fund], "fund": fund_rates.FUNDS[account.fund]["short"]})
        return Response({"month": month_label(today), "month_start": month_of(today),
                         "due": [{"id": i.pk, "name": i.name} for i in Investment.objects.filter(removed_at__isnull=True) if due(i, today)],
                         # Commission kept in the M-Pesa agency, waiting to be invested.
                         "commission": kept_in_agency(),
                         # Accounts that do not agree with the fund's own app, or were not checked since money last moved.
                         "fund_checks": checks})


class InvestmentFundView(APIView):
    """An account starts or stops following its fund's published rate (e.g. CIC's), which the app keeps up to date."""
    permission_classes = [HasLinTechPermission]
    permission_required = "accounting.add_investmentmovement"

    def post(self, request, pk):
        form = serializers.ChoiceField(choices=["", *fund_rates.FUNDS], allow_blank=True)
        fund = form.run_validation(request.data.get("fund", ""))
        investment = get_object_or_404(Investment, pk=pk)
        fund_rates.link(investment=investment, user=request.user, fund=fund)
        return Response(investment_row(Investment.objects.get(pk=pk)))


class FundRateCheckView(APIView):
    """Starts a look at the fund's rate when it is missing or due and nobody has looked lately. The look runs in the
    background (it takes a couple of minutes) and the page shows the rate when it arrives. Whatever happens, the
    business sees only whether a rate is there; why a look failed is for the platform owner.
    """
    permission_classes = [HasLinTechPermission]
    permission_required = "accounting.add_investmentmovement"

    def post(self, request, code):
        if code not in fund_rates.FUNDS:
            return Response({"detail": "Unknown fund."}, status=404)
        if not Investment.objects.filter(fund=code).exists():
            return Response({"detail": "None of your investments follow this fund."}, status=403)
        started = fund_rates.due(code)
        if started:
            transaction.on_commit(lambda: fund_rates.start_refresh(code))
        return Response({"started": started, "fund": fund_rates.summary(code)})


class InvestmentHolderView(APIView):
    """Whose account it is: the business's or the owner's own."""
    permission_classes = [HasLinTechPermission]
    permission_required = "accounting.add_investment"

    def post(self, request, pk):
        holder = serializers.ChoiceField(choices=[Investment.BUSINESS, Investment.OWN]).run_validation(request.data.get("holder"))
        investment = set_holder(investment=get_object_or_404(Investment, pk=pk, removed_at__isnull=True), user=request.user, holder=holder)
        return Response(investment_row(investment))


class SoldInput(serializers.Serializer):
    business_fund = serializers.IntegerField()
    occurred_on = serializers.DateField(required=False, allow_null=True)
    # Commission kept in the M-Pesa agency comes out of its drawer as cash, or is sent from its float.
    commission_from = serializers.ChoiceField(choices=["CASH", "FLOAT"], required=False, default="CASH")
    # The owner's own account, which the profit goes to, and what was really sent to each when not exactly what was held.
    own_fund = serializers.IntegerField(required=False, allow_null=True)
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0"), required=False, allow_null=True)
    profit = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0"), required=False, allow_null=True)
    idempotency_key = serializers.CharField(max_length=60)


class InvestSoldView(APIView):
    """Everything sold and not invested yet: the cost of the goods into the business's account, the profit into the
    owner's own account (all into the business's when the owner has none)."""
    permission_classes = [HasLinTechPermission]
    permission_required = "accounting.add_investmentmovement"

    def post(self, request):
        form = SoldInput(data=request.data)
        form.is_valid(raise_exception=True)
        d = form.validated_data
        business = get_object_or_404(Investment, pk=d["business_fund"])
        own = get_object_or_404(Investment, pk=d["own_fund"]) if d.get("own_fund") else None
        result = invest_sold(business_fund=business, own_fund=own, user=request.user, key=d["idempotency_key"], occurred_on=d.get("occurred_on"),
                             commission_from=d.get("commission_from", "CASH"), amount=d.get("amount"), profit=d.get("profit"))
        return Response({half: (m.amount if m else None) for half, m in result.items()}, status=201)


class TransferInput(serializers.Serializer):
    to = serializers.IntegerField()
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))
    whose = serializers.ChoiceField(choices=sorted(SOURCES))
    occurred_on = serializers.DateField(required=False, allow_null=True)
    note = serializers.CharField(required=False, allow_blank=True, default="")
    make_own = serializers.BooleanField(required=False, default=False)
    idempotency_key = serializers.CharField(max_length=60)


class InvestmentTransferView(APIView):
    """Money moved from this account to another one, staying whose it was."""
    permission_classes = [HasLinTechPermission]
    permission_required = "accounting.add_investmentmovement"

    def post(self, request, pk):
        form = TransferInput(data=request.data)
        form.is_valid(raise_exception=True)
        d = form.validated_data
        if d["make_own"]:
            _require(request, "accounting.add_investment")
        source = get_object_or_404(Investment, pk=pk, removed_at__isnull=True)
        target = get_object_or_404(Investment, pk=d["to"], removed_at__isnull=True)
        if d["whose"] == "BUSINESS" and target.holder == Investment.OWN and not d["make_own"]:
            d["note"] = purpose(d["note"])
        transfer(source=source, target=target, user=request.user, amount=d["amount"], whose=d["whose"], key=d["idempotency_key"],
                 occurred_on=d.get("occurred_on"), note=d["note"], make_own=d["make_own"])
        return Response(investment_row(Investment.objects.get(pk=pk)), status=201)
