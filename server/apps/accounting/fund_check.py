"""The app's accounts checked against what the fund's own app shows, one balance for each account.

CIC shows the owner's account and the business's separately, so each is compared on its own (until 2026-12-12 the app
took one balance for both together and called any difference interest, so money recorded in one account and sent to the
other was never noticed). A difference is explained, never absorbed:
- interest, only when the last month end's is not recorded yet and the amount is near what was expected;
- money the app has in one account that went into the other (moved between them, as investments.transfer does);
- anything else, which the owner says: not sent and still in the drawer, taken, a charge, or money put in.
Afterwards every account is exactly what the fund shows, or nothing is recorded. What the check showed is kept on the
account, so a difference left for later stays in sight, and so do moves made since.
"""
from datetime import timedelta
from decimal import Decimal
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from apps.tenancy.transactions import lock_business
from .ledger import money, paired, post_journal, resolve_branch
from .models import Investment, InvestmentMovement
from .services import audit

ZERO = Decimal("0")
CHECK = "fund-check:"  # the key of every record a check makes
DEPOSIT, WITHDRAWAL, FEE = InvestmentMovement.DEPOSIT, InvestmentMovement.WITHDRAWAL, InvestmentMovement.FEE
PLACES = ("CASH", "MPESA", "BANK", "OTHER")


def accounts_at(investment):
    """Every account of the same fund, e.g. the owner's and the business's at CIC."""
    if not investment.fund or investment.removed_at:
        raise ValidationError(f"{investment.name} follows no fund, so there is nothing to check it against.")
    return list(Investment.objects.filter(fund=investment.fund, removed_at__isnull=True).order_by("pk"))


def interest_due(account, today):
    """(month end, interest expected or None) for the last month end whose interest is not recorded yet, or None."""
    from .investment_interest import estimate_for
    from .investments import SETTLES, _live, month_end
    for end in [today.replace(day=1) - timedelta(days=1)] + ([today] if today == month_end(today) else []):
        if _live(account).filter(SETTLES, occurred_on__gte=end).exists() or not _live(account).filter(occurred_on__lte=end).exists():
            continue
        guess = estimate_for([account], today=end)
        # On the month's last day itself the fund may not have paid yet: only an amount near the estimate is taken for it.
        if (guess is None and end < today) or (guess and guess["net"] > 0):
            return end, guess["net"] if guess else None
    return None


def _moves(rows):
    """Money the fund has less of in one account and more of in another: [{from, to, amount}]."""
    short = [[r, -r["left"]] for r in rows if r["left"] < 0]
    over = [[r, r["left"]] for r in rows if r["left"] > 0]
    found = []
    while short and over:
        amount = min(short[0][1], over[0][1])
        found.append({"from": short[0][0]["investment"], "from_name": short[0][0]["name"], "to": over[0][0]["investment"],
                      "to_name": over[0][0]["name"], "amount": amount})
        for side in (short, over):
            side[0][1] -= amount
            if not side[0][1]:
                side.pop(0)
    return found


def compare(investment, balances, today=None):
    """Each account beside what the fund shows ({account id: balance}, one for every account). Nothing is recorded."""
    from .investments import _live, value
    today = today or timezone.localdate()
    accounts = accounts_at(investment)
    balances = {str(pk): shown for pk, shown in (balances or {}).items() if shown not in (None, "")}
    missing = [a.name for a in accounts if str(a.pk) not in balances]
    if missing:
        raise ValidationError(f"Enter what the fund shows for {' and '.join(missing)} too: money can be in the wrong account.")
    rows, warning = [], ""
    for a in accounts:
        shown, recorded = money(balances[str(a.pk)]), value(a)
        if shown < 0:
            raise ValidationError("A balance cannot be below zero.")
        gap, due = shown - recorded, interest_due(a, today)
        expected = due[1] if due else None
        interest = gap if due and gap > 0 and (expected is None or expected / 2 <= gap <= expected * 2) else ZERO
        if due and due[0] < today and gap - interest and not warning:
            about = f" (about {expected:,.2f} is expected)" if expected is not None else ""
            warning = (f"{a.name}: the interest of {due[0]:%-d %B %Y} is not recorded yet{about}, so the difference cannot be told apart from it. "
                       "Record that interest first with “Update from statement”, then check again.")
        since = a.fund_checked_at or timezone.now() - timedelta(days=14)
        rows.append({"investment": a.pk, "name": a.name, "holder": a.holder, "shown": shown, "recorded": recorded, "gap": gap,
                     "interest": interest, "interest_on": due[0] if interest else None, "left": gap - interest,
                     # What was recorded since the last check: where a difference comes from.
                     "recent": [{"id": m.pk, "kind": m.kind, "amount": m.amount, "occurred_on": m.occurred_on}
                                for m in _live(a).filter(created_at__gt=since).order_by("-occurred_on", "-pk")[:12]] if gap else []})
    return {"accounts": rows, "moves": _moves(rows), "agrees": not any(r["gap"] for r in rows), "warning": warning}


def _taken(account, amount, user, key, day, note):
    """The business's money the owner kept or spent themselves: out of its account, and out of the business."""
    from .investments import MOVED
    movement = InvestmentMovement.objects.create(investment=account, kind=WITHDRAWAL, amount=amount, business_amount=amount, whose="BUSINESS",
                                                 occurred_on=day, note=f"{note} Taken by you.", branch=resolve_branch(), idempotency_key=key, created_by=user)
    post_journal(key=f"{MOVED}:{movement.pk}", description=f"Taken by the owner from {account.name}"[:255], lines=paired("3000", "1400", amount),
                 branch=movement.branch, date=day, user=user)
    audit(movement, user, f"{account.name}: {amount} taken by the owner")


def _charged(account, amount, user, key, day, note):
    from .investments import book_earned
    movement = InvestmentMovement.objects.create(investment=account, kind=FEE, amount=amount, business_amount=amount, whose="BUSINESS",
                                                 occurred_on=day, note=f"{note} A charge the fund took.", branch=resolve_branch(),
                                                 idempotency_key=key, created_by=user)
    book_earned(movement, user)
    audit(movement, user, f"{account.name}: charge {amount}")


def _explain(account, amount, answer, user, key, day):
    """Records what the owner says a difference was: below zero the fund has less than the app, above it more."""
    from .investments import BUSINESS_MONEY, CAPITAL, OWNER, _day_end, _others, move
    own = account.holder == Investment.OWN
    answer, size = str(answer or "").upper(), abs(amount)
    note = f"Checked with the fund on {timezone.localdate():%-d %b %Y}: it showed {size:,.2f} {'more' if amount > 0 else 'less'}."
    common = {"investment": account, "user": user, "amount": size, "key": key, "occurred_on": day, "note": note}
    if amount < 0 and own and answer == "OUT":
        return move(kind=WITHDRAWAL, source=OWNER, **common)
    if amount < 0 and not own and answer in PLACES:
        return move(kind=WITHDRAWAL, source=BUSINESS_MONEY, place=answer, **common)
    if amount < 0 and not own and answer in ("TAKEN", "CHARGE"):
        return (_taken if answer == "TAKEN" else _charged)(account, size, user, key, day, note)
    if amount > 0 and answer == "SOLD":
        waiting = sum((v for *_, v in _others(None, None, _day_end(day))), ZERO)
        if waiting < size:
            raise ValidationError(f"The drawer, till and bank held only {waiting:,.2f} not invested yet on {day:%-d %b %Y}, not {size:,.2f}. "
                                  "Choose another answer, or another date.")
        return move(kind=DEPOSIT, with_business=True, rest_stays=True, **common)
    if amount > 0 and answer == "MINE":
        return move(kind=DEPOSIT, source=OWNER if own else CAPITAL, **common)
    raise ValidationError(f"Say what the {size:,.2f} {'more' if amount > 0 else 'less'} in {account.name} was.")


@transaction.atomic
def settle(*, investment, balances, recorded, user, key, moved=True, answers=None, occurred_on=None, leave=False):
    """Brings every account to exactly what the fund shows, and keeps the check. ``recorded`` is what the owner saw the
    app had when they answered: if it changed since, nothing is done. ``moved``: money short in one account and over in
    another went into the other one. ``answers`` {account id: what the rest was}, see _explain(). ``leave`` keeps the
    check without explaining the difference; it stays in sight until it is explained."""
    from .investments import BUSINESS_MONEY, OWNER, _day, record_statement, transfer, value
    lock_business()
    day, answers = _day(occurred_on), {str(pk): a for pk, a in (answers or {}).items()}
    seen = compare(investment, balances)
    rows = {r["investment"]: r for r in seen["accounts"]}
    if any(money((recorded or {}).get(str(pk), "0")) != r["recorded"] for pk, r in rows.items()):
        raise ValidationError("Something was recorded since you checked. Check again.")
    accounts = {a.pk: a for a in accounts_at(investment)}
    if not leave and not seen["agrees"]:
        if seen["warning"]:
            raise ValidationError(seen["warning"])
        for pk, r in rows.items():
            if r["interest"]:
                record_statement(investment=accounts[pk], user=user, key=f"{CHECK}{key}:interest:{pk}", interest=r["interest"],
                                 occurred_on=r["interest_on"], note=f"The fund's app showed {r['shown']:,.2f} on {timezone.localdate():%d %b %Y}")
        left = {pk: r["left"] for pk, r in rows.items()}
        for n, m in enumerate(seen["moves"] if moved else []):
            source = accounts[m["from"]]
            transfer(source=source, target=accounts[m["to"]], user=user, amount=m["amount"], key=f"{CHECK}{key}:{n}", occurred_on=day,
                     whose=OWNER if source.holder == Investment.OWN else BUSINESS_MONEY, note="where the fund shows it")
            left[m["from"]] += m["amount"]
            left[m["to"]] -= m["amount"]
        for pk, amount in left.items():
            if amount:
                _explain(accounts[pk], amount, answers.get(str(pk)), user, f"{CHECK}{key}:{pk}", day)
        for pk, r in rows.items():
            if value(accounts[pk]) != r["shown"]:
                raise ValidationError(f"{accounts[pk].name} would still not be what the fund shows. Nothing was recorded.")
    for pk, r in rows.items():
        Investment.objects.filter(pk=pk).update(fund_balance=r["shown"], fund_checked_at=timezone.now())
        audit(accounts[pk], user, f"Checked with the fund: it shows {r['shown']:,.2f}"
                                  + (f", the app had {r['recorded']:,.2f}" if r["gap"] else ", the same as the app")
                                  + (" (left to explain)" if leave and r["gap"] else ""))
    return status(Investment.objects.get(pk=investment.pk))


def status(investment):
    """How the account stands against the fund's own app: {checked_at, balance, gap, since, waiting}, or None when it
    follows no fund. gap is what the last check left unexplained (it closes by itself when the wrong record is undone
    or the missing one recorded); since is how many moves were recorded after it, not checked yet, and waiting is True
    when one of them is from before today."""
    from .investments import SIGN
    if not investment.fund:
        return None
    live = list(investment.movements.filter(reversed_at__isnull=True))
    at, today = investment.fund_checked_at, timezone.localdate()
    if at is None:
        return {"checked_at": None, "balance": None, "gap": ZERO, "since": len(live), "waiting": bool(live)}
    day = timezone.localtime(at).date()
    before = [m for m in live if m.created_at <= at or m.occurred_on < day]
    after = [m for m in live if not (m.created_at <= at or m.occurred_on < day)]
    return {"checked_at": at, "balance": investment.fund_balance,
            "gap": investment.fund_balance - sum((SIGN[m.kind] * m.amount for m in before), ZERO),
            "since": len(after), "waiting": any(timezone.localtime(m.created_at).date() < today for m in after)}
