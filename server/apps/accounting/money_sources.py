"""What made the business's money, part by part (2026-11-29, owner: "show cost of goods and profit for each part too and
add expandables for what is making the profit, goods sold, services in the cyber, interest, safaricom commission").

Each part's money in the investments is split at that part's own figures since it started into what its goods or
services had cost (money that buys them again) and the profit on them; commission and interest have no cost, so they
are all profit. Each part also lists what made its profit since the start: the goods sold, the services done, the
months Safaricom paid commission for, the phones M-KOPA paid for, the interest each account earned.
"""
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db.models import Count, Sum

ZERO = Decimal("0")
TOP = 12  # lines shown in each list; the rest are added up into one line


def _margin(units):
    """(cost share, revenue) of what the parts sold since the start, from the books' own figures."""
    from apps.inventory.dashboard import accrual_totals, pnl_rows
    sold = accrual_totals(pnl_rows(date(1900, 1, 1), date(9999, 12, 31)), units)
    if sold["revenue"] <= 0:
        return None
    return min(max(sold["cogs"] / sold["revenue"], ZERO), Decimal("1"))


def _sold_lines(channels, product_type):
    """[{name, quantity, sold, cost, profit}] by product since the start: completed sales, returns taken off."""
    from apps.commerce.models import SaleItem
    rows = (SaleItem.objects.filter(sale__status="COMPLETED", sale__channel__in=channels, variant__product__product_type=product_type)
            .values("variant__product__name").annotate(q=Sum("quantity"), back=Sum("returned_quantity"), net=Sum("net_amount"), cost=Sum("cost")))
    lines = []
    for row in rows:
        q = row["q"] or ZERO
        kept = (q - (row["back"] or ZERO)) / q if q else ZERO
        sold, cost = (row["net"] or ZERO) * kept, (row["cost"] or ZERO) * kept
        if sold or cost:
            lines.append({"name": row["variant__product__name"], "quantity": q - (row["back"] or ZERO),
                          "sold": sold.quantize(Decimal("0.01")), "cost": cost.quantize(Decimal("0.01")),
                          "profit": (sold - cost).quantize(Decimal("0.01"))})
    return lines


def _commission_months():
    from apps.mpesa.models import MpesaCommissionEntry
    rows = (MpesaCommissionEntry.objects.filter(reversed_at__isnull=True).values("period").annotate(v=Sum("amount")).order_by("-period"))
    return [{"name": f"{row['period']:%B %Y}", "profit": row["v"]} for row in rows if row["v"]]


def _mkopa_phones():
    from apps.mkopa.models import MkopaSale
    rows = (MkopaSale.objects.filter(reversed_at__isnull=True, paid_by__isnull=False).values("phone__name")
            .annotate(n=Count("pk"), v=Sum("commission_received")).order_by("-v"))
    return [{"name": row["phone__name"], "quantity": row["n"], "profit": row["v"] or ZERO} for row in rows if row["v"]]


def _interest_lines():
    from .investments import SIGN
    from .models import InvestmentMovement
    totals = defaultdict(lambda: ZERO)
    rows = InvestmentMovement.objects.filter(kind__in=(InvestmentMovement.INTEREST, InvestmentMovement.FEE), reversed_at__isnull=True)
    for day, name, kind, amount in rows.values_list("occurred_on", "investment__name", "kind", "business_amount"):
        if amount:
            totals[(day.year, day.month, name)] += SIGN[kind] * amount
    return [{"name": f"{date(y, m, 1):%B %Y} · {name}", "profit": v} for (y, m, name), v in sorted(totals.items(), reverse=True) if v]


def _top(lines):
    """The lines that made the most profit first; the rest added up into one line."""
    lines = sorted(lines, key=lambda line: line["profit"], reverse=True)
    if len(lines) <= TOP:
        return lines
    rest = lines[TOP:]
    tail = {"name": f"{len(rest)} more", "profit": sum((line["profit"] for line in rest), ZERO)}
    for key in ("sold", "cost"):
        if key in rest[0]:
            tail[key] = sum((line[key] for line in rest), ZERO)
    return lines[:TOP] + [tail]


def breakdown(parts, interest, cost_total=None):
    """{"parts": [{"unit", "label", "amount", "cost", "profit", "margin", "made": [...lines], "made_title"}], "interest",
    "interest_made": [...]}: each part's money in the investments, its cost of goods and profit, and what made it."""
    from .money_mode import money_names
    from apps.commerce.models import Sale
    names = {**money_names(), "OWNER": "Your own money put in"}
    order = ["SHOP", "CYBER", "MPESA", "MKOPA", "OWNER"]
    rows = []
    for unit, amount in sorted(parts.items(), key=lambda item: order.index(item[0]) if item[0] in order else 9):
        row = {"unit": unit, "label": names.get(unit, unit), "amount": amount, "cost": None, "profit": None, "margin": None, "made": []}
        if unit in ("SHOP", "CYBER"):
            share = _margin([unit])
            if share is not None:
                row["cost"] = (amount * share).quantize(Decimal("0.01"))
                row["profit"] = amount - row["cost"]
                row["margin"] = ((1 - share) * 100).quantize(Decimal("0.1"))
            row["made"] = _top(_sold_lines([Sale.POS, Sale.ONLINE], "STOCK_ITEM") if unit == "SHOP" else _sold_lines([Sale.CYBER], "SERVICE"))
            row["made_title"] = "Goods sold since the start" if unit == "SHOP" else "Services done since the start"
        elif unit in ("MPESA", "MKOPA"):
            row["cost"], row["profit"], row["margin"] = ZERO, amount, Decimal("100.0")
            row["made"] = _top(_commission_months() if unit == "MPESA" else _mkopa_phones())
            row["made_title"] = "Commission Safaricom paid, by month" if unit == "MPESA" else "Commission M-KOPA paid, by phone"
        rows.append(row)
    # The cost of goods of all the parts is the one the business's money shows (business_split, read from each sale's
    # cost as it was paid): the shop's is what is left of it after the other parts', so the figures never disagree.
    shop = next((row for row in rows if row["unit"] == "SHOP"), None)
    if cost_total is not None and shop and shop["amount"] > 0:
        others = sum((row["cost"] or ZERO for row in rows if row is not shop), ZERO)
        shop["cost"] = min(max(cost_total - others, ZERO), shop["amount"])
        shop["profit"] = shop["amount"] - shop["cost"]
        shop["margin"] = (shop["profit"] / shop["amount"] * 100).quantize(Decimal("0.1"))
    return {"parts": rows, "interest": interest, "interest_made": _top(_interest_lines())}
