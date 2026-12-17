"""A fund's statement laid over the app's records of the same real account, so the two agree line for line.

Money sent to a money market fund reaches it a day or more later (a weekend, the fund's cut-off time), and it earns
interest only from the day the fund has it. The app records money on the day it was sent, so its dates run ahead of
the statement's. Here each record is matched to its statement line and takes the statement's date and transaction
number. What the statement shows that the app does not have, such as an instant-withdrawal charge or deposits recorded
here as one lump, is recorded to match. Then the month's interest is worked out again from those dates.

A statement line is {"no", "date" (date), "kind": DEPOSIT | WITHDRAWAL | INTEREST, "amount", "tax"} (tax on interest
only), as read from the fund's statement (CIC: Trans No, Trans Date, Deposit / Withdrawal / Interest, Withholding Tax).
"""
from datetime import timedelta
from decimal import Decimal
from django.db import transaction
from rest_framework.exceptions import ValidationError
from apps.tenancy.transactions import lock_business
from .models import Investment, InvestmentMovement
from .services import audit

DEPOSIT, WITHDRAWAL = InvestmentMovement.DEPOSIT, InvestmentMovement.WITHDRAWAL
# Records that move money only on paper inside the app (whose it is, or which of the app's accounts holds it): the
# fund never sees them, so they are never matched to a statement line.
PAPER = ("business-money-in:", "transfer:")
# A lump recorded so the app's total agreed with the fund before its lines were known.
LUMP = "cic-align-"
# How many days after it was sent the fund may first show a deposit or withdrawal.
LATE = 7
# The fund's charge for a withdrawal (instant, or to the phone) is its own line, next to the withdrawal's (transaction numbers one apart).
CHARGE_AT_MOST = Decimal("100")


def _charges(rows):
    """{charge line no: withdrawal line} for each withdrawal charge on the statement."""
    found = {}
    withdrawals = [r for r in rows if r["kind"] == WITHDRAWAL]
    for row in withdrawals:
        if row["amount"] > CHARGE_AT_MOST:
            continue
        parent = next((w for w in withdrawals if w is not row and w["date"] == row["date"] and w["amount"] > CHARGE_AT_MOST
                       and abs(int(w["no"]) - int(row["no"])) == 1), None)
        if parent:
            found[row["no"]] = parent
    return found


def plan(investment, rows, start, end):
    """What it takes for the app's records of the real account (every app account on the same fund account) from start
    to end to match the statement's lines. Nothing is changed. Returns {redate: [(movement, line)], charges: [(movement,
    line)], lumps: [(movement, [lines])], left_lines, left_records}."""
    from .investments import same_fund_account
    accounts = same_fund_account(investment)
    lines = sorted((r for r in rows if start <= r["date"] <= end and r["kind"] in (DEPOSIT, WITHDRAWAL)), key=lambda r: (r["date"], int(r["no"])))
    charge_of = _charges(lines)
    live = list(InvestmentMovement.objects.filter(investment__in=accounts, reversed_at__isnull=True, occurred_on__gte=start,
                                                  occurred_on__lte=end, kind__in=[DEPOSIT, WITHDRAWAL]).order_by("occurred_on", "pk"))
    lumps = [m for m in live if m.idempotency_key.startswith(LUMP)]
    records = [m for m in live if m.charge_of_id is None and not m.idempotency_key.startswith(PAPER + (LUMP,))]
    matched, redate, unmatched, inside = {}, [], [], []
    # A withdrawal to the phone may be one line on the statement, its charge in it.
    cost = {m.charge_of_id: m for m in InvestmentMovement.objects.filter(charge_of__in=live, reversed_at__isnull=True)}
    for line in (r for r in lines if r["no"] not in charge_of):
        fits = [m for m in records if m.pk not in matched and m.kind == line["kind"] and line["amount"] in (m.amount, m.amount + (cost[m.pk].amount if m.pk in cost else 0))
                and m.occurred_on <= line["date"] <= m.occurred_on + timedelta(days=LATE)]
        if not fits:
            unmatched.append(line)
            continue
        # The fund takes money in the order it was sent, so the earliest record of the same amount is this line.
        chosen = min(fits, key=lambda m: (m.occurred_on, m.pk))
        matched[chosen.pk] = line
        redate.append((chosen, line))
        if line["amount"] != chosen.amount:
            inside.append((cost[chosen.pk], line))
    by_line = {line["no"]: movement for movement, line in redate}
    redate += inside
    charges = []
    for no, parent in charge_of.items():
        line = next(r for r in lines if r["no"] == no)
        withdrawal = by_line.get(parent["no"])
        if not withdrawal:
            unmatched.append(line)
            continue
        recorded = withdrawal.charges.filter(reversed_at__isnull=True, amount=line["amount"]).first()
        if recorded:
            redate.append((recorded, line))
        else:
            charges.append((withdrawal, line))
    replaced = []
    for lump in lumps:
        day = [r for r in unmatched if r["date"] == lump.occurred_on]
        added = sum((line["amount"] for _, line in charges if line["date"] == lump.occurred_on), Decimal("0"))
        signed = sum((r["amount"] if r["kind"] == DEPOSIT else -r["amount"] for r in day), Decimal("0"))
        if day and signed - added == (lump.amount if lump.kind == DEPOSIT else -lump.amount):
            replaced.append((lump, day))
            unmatched = [r for r in unmatched if r not in day]
    left = [m for m in records if m.pk not in matched] + [m for m in lumps if m not in [l for l, _ in replaced]]
    return {"redate": redate, "charges": charges, "lumps": replaced, "left_lines": unmatched, "left_records": left}


@transaction.atomic
def apply(found, *, user, key):
    """Records what plan() found: dates and transaction numbers from the statement, the charges it shows, and each lump
    replaced by its own lines. Each change is kept in the audit log with what it was before."""
    from .investments import CHARGES, INSTANT, PHONE, _charge, undo
    lock_business()
    for movement, line in found["redate"]:
        before = {"occurred_on": str(movement.occurred_on), "reference": movement.reference}
        reference = movement.reference or line["no"]
        InvestmentMovement.objects.filter(pk=movement.pk).update(occurred_on=line["date"], reference=reference, fund_dated=True)
        audit(movement, user, f"Dated {line['date']} and numbered {line['no']} as on the fund's statement", before=before)
    for withdrawal, line in found["charges"]:
        InvestmentMovement.objects.filter(pk=withdrawal.pk).update(speed=PHONE if line["amount"] <= CHARGES[PHONE] else INSTANT)
        withdrawal.refresh_from_db()
        mine = withdrawal.investment.holder == Investment.BUSINESS and withdrawal.whose == "BUSINESS"
        charge = _charge(withdrawal, line["amount"], user, business=mine)
        InvestmentMovement.objects.filter(pk=charge.pk).update(reference=line["no"], occurred_on=line["date"], fund_dated=True)
    for lump, day in found["lumps"]:
        if lump.whose != "OWNER":
            raise ValidationError("Only a lump of the owner's own money can be replaced by its statement lines.")
        undo(movement=lump, user=user, reason="Replaced by its own lines from the fund's statement")
        for line in day:
            made = InvestmentMovement.objects.create(
                investment=lump.investment, kind=line["kind"], amount=line["amount"], occurred_on=line["date"], whose="OWNER",
                source="OWNER", business_amount=Decimal("0"), reference=line["no"], branch=lump.branch, fund_dated=True,
                note="From the fund's statement", idempotency_key=f"{key}:{line['no']}"[:100], created_by=user)
            audit(made, user, f"{line['kind'].title()} {line['amount']} on {line['date']} from the fund's statement ({line['no']})")


@transaction.atomic
def recount_interest(*, investment, user, balance, month_end, read_on, key, gross=None, reference=""):
    """The interest the fund credited at month_end, worked out again now the records carry the fund's dates: the
    interest already recorded for that day on the real account is undone and the fund's balance (as its app showed
    it on read_on, less anything put in or taken out after month_end) is shared out again by whose money earned it.
    gross: the interest before tax the statement shows, shared the same way; reference: the statement's number for it."""
    from .investments import app_balance, record_statement, same_fund_account, undo, value_on
    lock_business()
    accounts = same_fund_account(investment)
    for earned in InvestmentMovement.objects.filter(investment__in=accounts, reversed_at__isnull=True, occurred_on=month_end,
                                                    kind__in=[InvestmentMovement.INTEREST, InvestmentMovement.FEE]):
        undo(movement=earned, user=user, reason="Worked out again from the fund's statement dates")
    seen = app_balance(investment, balance, today=month_end)
    note = f"The fund showed {balance:,.2f} on {read_on:%d %b %Y}; shared by whose money earned it"
    shares_of_gross, left = {}, Decimal(gross) if gross is not None else None
    for n, part in enumerate(seen["parts"]):
        if left is None:
            break
        last = n == len(seen["parts"]) - 1
        shares_of_gross[part["investment"]] = left if last else (Decimal(gross) * part["amount"] / seen["interest"]).quantize(Decimal("0.01"))
        left -= 0 if last else shares_of_gross[part["investment"]]
    for part in seen["parts"]:
        account = Investment.objects.get(pk=part["investment"])
        guess = {"net": part["predicted"], "since": seen["since"]} if part.get("predicted") is not None else None
        record_statement(investment=account, user=user, key=f"{key}:{account.pk}", balance=value_on(account, month_end) + part["amount"],
                         occurred_on=month_end, note=note, predicted=guess, gross=shares_of_gross.get(part["investment"]),
                         reference=reference)
    return seen
