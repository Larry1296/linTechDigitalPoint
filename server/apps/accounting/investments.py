"""Money kept in an investment such as a money market fund (MMF), and taken back out.

Each time money is put in or taken out the owner says whose it is:
- The business's money (BUSINESS): taken from one of its places (cash drawer, Lipa na M-Pesa till, bank, other) and
  kept in the investment until it is needed, e.g. for stock, then taken back to a place or paid to a supplier. It is
  still the business's money, only kept somewhere else: the place goes down and "Investments" (1400) goes up by the same
  amount, so its money, net worth, sales, costs and each part's figures stay as they are.
- The owner's own money (OWNER): never in the books, and never from or into the business's places.
The interest each statement shows (its balance less what the app expects: put in, less taken out, plus interest and
less fees recorded before) is all the business's profit ("Interest earned on investments", 4910) and adds to the
business's money in the investment; fees or a loss lower both (6200). The Investments page shows how much of each
investment is the business's and how much the owner's own. Mistakes are undone, never edited or deleted.

Records from before (money moved through the business's places with a business share, from before 2026-10-25) were
separated once by settle_books() and stay as the owner's own. The M-Pesa agency's cash and float are never used.
"""
from datetime import datetime, time, timedelta
from decimal import Decimal
from django.db import transaction
from django.db.models import Q as models_q, Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from apps.tenancy.transactions import lock_business
from .ledger import money, paired, post_journal, resolve_branch, reverse_journal
from .models import CashEntry, Investment, InvestmentMovement, JournalEntry
from .services import audit, post, reverse as reverse_cash

BUSINESS = {"CASH", "MPESA", "BANK", "OTHER"}
AGENCY = {"AGENCY_CASH", "AGENCY_FLOAT"}
OWNER = "OWNER"
EARLIER = "EARLIER"
# Where money once came from or went before investments were kept apart from the business; only OWNER is used now.
WORDS = {"CASH": "the cash drawer", "MPESA": "the Lipa na M-Pesa till", "BANK": "the bank", "OTHER": "other money",
         "AGENCY_CASH": "the agency's cash", "AGENCY_FLOAT": "the agency's float", EARLIER: "business money put in earlier"}
BUSINESS_MONEY = "BUSINESS"
# The owner's own money put into the business (2026-11-29, owner: "personal money… vise versa"): it goes into a
# business account and becomes the business's money (Dr 1400 / Cr 3000), as the owner putting money into the business.
CAPITAL = "CAPITAL"
SOURCES = {OWNER, BUSINESS_MONEY}
PLACE_WORDS = {"CASH": "the cash drawer", "MPESA": "the Lipa na M-Pesa till", "BANK": "the bank", "OTHER": "other money"}
APART = ("Say whose money it is: the business's, from or back to its cash drawer, till, bank or other money, or your own. "
         "Only money taken out can go into the M-Pesa agency's float.")
# Kinds of investment and how risky each is, from 1 (safest) to 5. A money market fund lends short term to the
# government and banks, so its value rarely falls; shares can fall a lot. It is the kind's risk, not a rating of the
# fund manager: a fund's own fact sheet gives its risk profile.
KINDS = {
    "MMF": {"label": "Money market fund", "risk": 1, "risk_label": "Low",
            "risk_note": "Short-term loans to government and banks; rarely falls, quick to withdraw."},
    "TBILL": {"label": "Treasury bills or bonds", "risk": 1, "risk_label": "Low",
              "risk_note": "Lent to the Government of Kenya. Bills are safe if held to the end; bonds sold early can lose value."},
    "FIXED_DEPOSIT": {"label": "Bank fixed deposit", "risk": 1, "risk_label": "Low",
                      "risk_note": "Kept at a bank for a fixed time. Taking it out early can cost the interest."},
    "SACCO": {"label": "Sacco deposits", "risk": 2, "risk_label": "Low to medium",
              "risk_note": "Safe in a well-run Sacco licensed by SASRA; it depends on how the Sacco is managed. Deposits are often slow to withdraw."},
    "FIXED_INCOME": {"label": "Fixed income or bond fund", "risk": 2, "risk_label": "Low to medium",
                     "risk_note": "Longer loans to the government and companies. The value can dip when interest rates rise."},
    "BALANCED": {"label": "Balanced fund", "risk": 3, "risk_label": "Medium",
                 "risk_note": "Part bonds, part shares. The value goes up and down; best left for a few years."},
    "EQUITY": {"label": "Shares or equity fund", "risk": 4, "risk_label": "High",
               "risk_note": "Shares in companies. The value can fall a lot in a bad year; only money you will not need for years."},
    "OTHER": {"label": "Other", "risk": None, "risk_label": "Unknown",
              "risk_note": "Ask where the money is kept and whether the scheme is licensed by the CMA, CBK or SASRA."},
}


def kind_row(kind):
    return {"code": kind, **KINDS.get(kind, KINDS["OTHER"])}


SIGN = {InvestmentMovement.DEPOSIT: 1, InvestmentMovement.INTEREST: 1, InvestmentMovement.WITHDRAWAL: -1, InvestmentMovement.FEE: -1}

# A statement's interest or loss, from which the next interest is counted. A charge the fund took on its own (an instant
# withdrawal's, or one found by fund_check) settles nothing: the month's interest is still to come.
SETTLES = models_q(kind=InvestmentMovement.INTEREST) | models_q(kind=InvestmentMovement.FEE, charge_of__isnull=True, statement_balance__isnull=False)


def settles(movement):
    """SETTLES for one record already read."""
    return movement.kind == InvestmentMovement.INTEREST or (
        movement.kind == InvestmentMovement.FEE and movement.charge_of_id is None and movement.statement_balance is not None)


def _live(investment):
    return investment.movements.filter(reversed_at__isnull=True)


def totals(investment):
    """{kind: total} of everything not undone."""
    rows = _live(investment).values("kind").annotate(v=Sum("amount"))
    result = {kind: Decimal("0") for kind in SIGN}
    result.update({row["kind"]: row["v"] for row in rows})
    return result


def value(investment):
    """What the investment holds now, as far as the app knows: put in, less taken out, plus interest, less fees."""
    return sum((SIGN[kind] * amount for kind, amount in totals(investment).items()), Decimal("0"))


def _business(movement):
    return movement.amount if movement.business_amount is None else movement.business_amount


def business_value(investment):
    """The part of what the investment holds that is the business's money, as in the books (1400)."""
    return sum((SIGN[m.kind] * _business(m) for m in _live(investment)), Decimal("0"))


def shares(investment):
    """How the investment splits between the business and the owner's own money from outside it:
    {shop, owner}: the money put in and not taken out, by where it came from (together, the total invested);
    {shop_interest, owner_interest}: each one's share of the interest less fees; {shop_value, owner_value}: what each holds now."""
    put = {"shop": Decimal("0"), "owner": Decimal("0")}
    earned = {"shop": Decimal("0"), "owner": Decimal("0")}
    for m in _live(investment):
        mine = _business(m)
        target = put if m.kind in (InvestmentMovement.DEPOSIT, InvestmentMovement.WITHDRAWAL) else earned
        target["shop"] += SIGN[m.kind] * mine
        target["owner"] += SIGN[m.kind] * (m.amount - mine)
    held = {side: put[side] + earned[side] for side in put}
    # Interest taken out shows as less put in; what was put in never shows below zero.
    principal = {side: min(max(put[side], Decimal("0")), max(held[side], Decimal("0"))) for side in put}
    return {"shop": principal["shop"], "owner": principal["owner"], "shop_interest": earned["shop"], "owner_interest": earned["owner"],
            "shop_value": held["shop"], "owner_value": held["owner"]}


def business_sources(investment):
    """{part: net amount} of the business's money put in and not taken back, by the part whose money it was (SHOP,
    CYBER or MPESA, as its place's cash entry says). Interest is not in it: with business_interest it adds up to the
    business's money in the investment (shares()["shop_value"])."""
    result = {}
    for m in _live(investment).filter(kind__in=(InvestmentMovement.DEPOSIT, InvestmentMovement.WITHDRAWAL)).select_related("entry"):
        mine = _business(m)
        if not mine:
            continue
        unit = (m.entry.business_unit if m.entry_id else "") or "SHOP"
        result[unit] = result.get(unit, Decimal("0")) + SIGN[m.kind] * mine
    return result


def parts_in_investments():
    """{part: amount} of the business's money in its investments, by the part whose money it is (SHOP, CYBER, MPESA
    for the agency's commission, MKOPA…), read from the cash book: everything each part brought into the business's
    places and spent from them, less its share of what the places still hold (2026-11-29, owner: the M-Pesa and
    M-KOPA commission never showed: deposits sent from one place took every part's money, and were all named after
    the place's part). Money the owner put in or took through the accounts is under OWNER. With interest
    (shares()["shop_interest"] summed) the parts add up to the business's money in its investments."""
    rows = CashEntry.objects.filter(account__payment_method__in=BUSINESS)
    brought, waiting, total = {}, {}, Decimal("0")
    # The cash book in order: each part's money waits in the places until money goes into an investment; a deposit
    # takes from every part's waiting money in its share, and emptying the places leaves nothing waiting.
    for unit, kind, amount in rows.order_by("occurred_at", "pk").values_list("business_unit", "kind", "amount").iterator():
        total += amount
        if kind != "INVESTMENT":
            brought[unit] = brought.get(unit, Decimal("0")) + amount
            waiting[unit] = waiting.get(unit, Decimal("0")) + amount
        elif total <= 0:
            waiting = {}
        else:
            # Money put in comes out of its own part's waiting money (taken back, it waits there again); more than that
            # part had came from the others' money in the same drawer, in their shares.
            waiting[unit] = waiting.get(unit, Decimal("0")) + amount
            if waiting[unit] < 0:
                short, waiting[unit] = -waiting[unit], Decimal("0")
                others = sum((v for u, v in waiting.items() if v > 0), Decimal("0"))
                if others > 0:
                    take = min(short, others) / others
                    waiting = {u: (v - v * take if v > 0 else v) for u, v in waiting.items()}
    result = {u: brought.get(u, Decimal("0")) - waiting.get(u, Decimal("0")) for u in set(brought) | set(waiting)}
    result = {u: v.quantize(Decimal("0.01")) for u, v in result.items()}
    if total > 0 and result:
        # Rounding lands on the largest part, so the parts add up to the money in the investments exactly.
        gap = sum(brought.values(), Decimal("0")) - total - sum(result.values(), Decimal("0"))
        if gap:
            biggest = max(result, key=lambda u: result[u])
            result[biggest] += gap
    put_in, taken = owner_moves_total()
    if put_in or taken:
        result["OWNER"] = put_in - taken
    return {u: v for u, v in result.items() if v}


def _amount(raw):
    amount = money(raw)
    if amount <= 0:
        raise ValidationError("Enter an amount above zero.")
    return amount


def _day(occurred_on):
    day = occurred_on or timezone.localdate()
    if day > timezone.localdate():
        raise ValidationError("The date cannot be in the future.")
    return day


def _day_end(day):
    """The end of ``day`` (None for today: everything so far)."""
    return None if day == timezone.localdate() else timezone.make_aware(datetime.combine(day, time.max))


def _moment(day):
    return timezone.now() if day == timezone.localdate() else timezone.make_aware(datetime.combine(day, time(12)))


@transaction.atomic
def open_investment(*, user, name, account_number="", notes="", tax_rate=Decimal("15"), kind="MMF", holder=Investment.BUSINESS):
    lock_business()
    if holder not in (Investment.BUSINESS, Investment.OWN):
        raise ValidationError("Say whose account it is: the business's or your own.")
    name = " ".join(str(name or "").split())
    if kind not in KINDS:
        raise ValidationError("Choose what kind of investment it is.")
    if len(name) < 2:
        raise ValidationError("Enter the name of the fund or account, e.g. Sanlam MMF.")
    if Investment.objects.filter(name__iexact=name, removed_at__isnull=True).exists():
        raise ValidationError("You already have an investment with this name.")
    # A removed account keeps its history under its old name; the name is freed by renaming it.
    for old in Investment.objects.filter(name__iexact=name, removed_at__isnull=False):
        Investment.objects.filter(pk=old.pk).update(name=f"{old.name[:90]} (removed #{old.pk})")
    investment = Investment.objects.create(name=name[:120], account_number=str(account_number or "").strip()[:60],
                                           notes=str(notes or "").strip(), tax_rate=tax_rate, kind=kind, holder=holder, created_by=user)
    audit(investment, user, f"Investment account {name} added ({'your own' if holder == Investment.OWN else 'the business'+chr(39)+'s'})")
    return investment


@transaction.atomic
def set_holder(*, investment, user, holder):
    """Whose account it is. It becomes the owner's own only while it holds none of the business's money: that money
    (and the interest it earned) is the business's and must be taken out, or moved, first."""
    lock_business()
    investment = Investment.objects.select_for_update().get(pk=investment.pk)
    if holder not in (Investment.BUSINESS, Investment.OWN):
        raise ValidationError("Say whose account it is: the business's or your own.")
    if holder == investment.holder:
        return investment
    if holder == Investment.OWN and business_value(investment):
        raise ValidationError(f"{investment.name} still holds {business_value(investment):,.2f} of the business's money. Move it to the "
                              "business's account first: “Move to another account” on this card, with “Then make it my own account” ticked, "
                              "does both in one step.")
    Investment.objects.filter(pk=investment.pk).update(holder=holder)
    investment.refresh_from_db()
    audit(investment, user, f"{investment.name} is now {'your own account' if holder == Investment.OWN else 'the business' + chr(39) + 's account'}")
    return investment


def own_value(investment):
    """What the investment holds of the owner's own money."""
    return value(investment) - business_value(investment)


@transaction.atomic
def move(*, investment, user, kind, amount, source=OWNER, place=None, unit=None, key, occurred_on=None, reference="", note="",
         session_id=None, purchase=None, speed="", charge=None, alone=False, with_business=False, rest_stays=False):
    """Money put in (DEPOSIT) or taken out (WITHDRAWAL). source BUSINESS: the business's money, from or back to ``place``
    (CASH, MPESA, BANK or OTHER), moved in the books between that place and Investments (1400). source OWNER: the
    owner's own money, which never reaches the books. A withdrawal may name the stock purchase it paid for.

    A withdrawal says how it was paid (``speed``): STANDARD, to the bank for free; PHONE, standard but straight to the
    mobile phone, or INSTANT, each for a ``charge`` (CIC's are 13 and 100, see CHARGES) that leaves the fund too. The charge is recorded with it, linked, as the owner's own money taken out: it is the
    owner's own cost, as the owner chose on 2026-11-02.

    The business's money put in takes all it holds that was not invested yet, from every place (see gather());
    ``alone`` puts in from that place only, for several places put in at once, each one named.

    ``with_business`` (money put in, 2026-12-09, owner: "when i am investing it asks me whether the business money is in
    the amount"): the amount includes everything sold and not invested yet, from every place. Into the business's
    account it is the business's money (more is the owner's own put into the business); into the owner's own account
    the owner takes it out of the places first (a DRAWING, Dr 3000 / Cr place, profit unchanged) and the whole amount is
    their own money there. Either way it is at least what the places hold.

    ``rest_stays`` (2026-12-12: 2,928 was recorded when 2,900 was sent, so the app drifted from CIC): the owner says only
    this much was sent and the rest is still in the drawer, till or bank; it stays there, not invested yet."""
    from .ledger import cash_code
    from .money_check import _drawer
    lock_business()
    existing = InvestmentMovement.objects.filter(idempotency_key=key).first()
    if existing:
        return existing
    investment = Investment.objects.select_for_update().get(pk=investment.pk)
    if investment.removed_at:
        raise ValidationError(f"{investment.name} was removed. Add it again to record money in it.")
    if kind not in {InvestmentMovement.DEPOSIT, InvestmentMovement.WITHDRAWAL}:
        raise ValidationError("Choose money put in or money taken out.")
    taking = []  # with_business into the owner's own account: (method, unit, amount) the owner takes from each place
    if with_business and kind == InvestmentMovement.DEPOSIT:
        waiting = _others(None, None, _day_end(_day(occurred_on)))
        # More than what was sold: money taken out and not spent goes back in first, then the owner's own.
        waiting = _with(waiting, _put_back(money(amount) - sum((v for *_, v in waiting), Decimal("0")), _day(occurred_on)))
        if investment.holder == Investment.BUSINESS:
            source = BUSINESS_MONEY if waiting else CAPITAL
            place, unit = (waiting[0][0], waiting[0][1]) if waiting else (None, None)
        else:
            source, taking = OWNER, waiting
    source = str(source or OWNER).upper()
    capital = source == CAPITAL
    # Your own money taken out into the business (2026-12-11, owner: a cost bigger than the money in hand is paid by
    # taking money out of an investment first): it leaves the account as your own and lands in the business's drawer,
    # till or bank as your own money put into the business (Dr place / Cr 3000), so that place can pay the cost.
    into = None
    if capital and kind == InvestmentMovement.WITHDRAWAL:
        into = str(place or "").upper()
        if into not in BUSINESS:
            raise ValidationError("Choose where your money goes in the business: the cash drawer, Lipa na M-Pesa till, bank or other money.")
        into_unit = _drawer(into, unit) or (unit if unit else "SHOP")
        source, capital, place = OWNER, False, None
    if capital:
        if kind != InvestmentMovement.DEPOSIT or investment.holder != Investment.BUSINESS:
            raise ValidationError("Your own money is put into the business by adding it to the business's account.")
        source = BUSINESS_MONEY
    if source not in SOURCES:
        raise ValidationError(APART)
    business = source == BUSINESS_MONEY
    if business and investment.holder == Investment.OWN:
        raise ValidationError(f"{investment.name} is your own account: the business's money goes into the business's account. "
                              "The profit from sales comes here with “Invest what was sold”.")
    place = "" if capital else str(place or "").upper()
    if business and not capital and place not in BUSINESS:
        raise ValidationError("Choose where the business's money " + ("comes from" if kind == InvestmentMovement.DEPOSIT else "goes")
                              + ": the cash drawer, Lipa na M-Pesa till, bank or other money.")
    amount, day = _amount(amount), _day(occurred_on)
    putting_in = kind == InvestmentMovement.DEPOSIT
    speed = "" if putting_in else str(speed or "").upper()
    if speed not in SPEEDS:
        raise ValidationError("Choose how the money was taken out: standard to the bank (free), standard to the phone, or instant (each with a charge).")
    charge = Decimal("0") if speed not in CHARGES else CHARGES[speed] if charge in (None, "") else money(charge)
    if charge < 0:
        raise ValidationError("The withdrawal charge cannot be below zero.")
    unit = (_drawer(place, unit) or (unit if unit else "SHOP")) if business and not capital else None
    # The business's money put in empties its place (2026-11-14, owner: what was sold and not yet invested sits in the
    # drawer, and putting money in can never be less than it, so what is left in the drawer is only money sold since).
    # All of the business's money goes in together (2026-11-18, owner: "when i mean shop i mean till, bank and drawer all
    # combined, everything is invested"): what the drawer, till and bank hold that was not invested yet goes in with it,
    # whichever place it was sent from, so putting in can never be less than all of it.
    others, mine = [], Decimal("0") if capital else amount
    if business and putting_in and not capital:
        others = [] if alone else _others(place, unit, _day_end(day))
        here = max(held_on(place, unit, day), Decimal("0"))
        held = here + sum((v for *_, v in others), Decimal("0"))
        if amount < held and rest_stays:
            here = min(here, amount)
            others, held = _capped(others, amount - here), amount
        if amount < held:
            spread = _spread([(place, unit, here), *others])
            raise ValidationError(f"The business held {held:,.2f} sold and not invested yet on {day:%-d %b %Y} ({spread}). Put in at least "
                                  f"{held:,.2f}: all of it goes into {investment.name}. Anything more is your own money put into the business.")
        elif amount > held:
            # Money taken out and not spent goes back in before any of the owner's own.
            from .money_mode import separate_cash
            mine_only = place if alone else None
            back = _put_back(amount - held, day, method=mine_only, unit=unit if mine_only == "CASH" and separate_cash() else None)
            same = [row for row in back if row[0] == place and (place != "CASH" or not separate_cash() or row[1] == unit)]
            here += sum((v for *_, v in same), Decimal("0"))
            others = _with(others, [row for row in back if row not in same])
            held += sum((v for *_, v in back), Decimal("0"))
        # What the places held is the business's money from them; anything more is the owner's own money put into the
        # business with it (2026-11-29, owner: the business's account holds only the business's money), so all of it is
        # the business's from now on. ``mine`` is what came from the places.
        mine = held
    if taking:
        if rest_stays:
            taking = _capped(taking, amount)
        held = sum((v for *_, v in taking), Decimal("0"))
        if amount < held:
            raise ValidationError(f"The business held {held:,.2f} sold and not invested yet on {day:%-d %b %Y} ({_spread(taking)}). "
                                  f"With the business's money in it, put in at least {held:,.2f}.")
    charge_business = False
    if not putting_in:
        holds = business_value(investment) if business else own_value(investment)
        if amount > holds:
            whose_words = "of the business's money" if business else "of your own money"
            raise ValidationError(f"{investment.name} only holds {holds:,.2f} {whose_words} as far as the app knows. "
                                  "If the statement shows more, record the interest first.")
        own_left = own_value(investment) - (Decimal("0") if business else amount)
        # The charge is the owner's own cost where their own money is in the account (2026-11-02); in the business's
        # account it is the business's cost, a fee paid from its money (2026-11-29).
        business_left = business_value(investment) - (amount if business else Decimal("0"))
        charge_business = charge > own_left
        if charge > own_left and (investment.holder != Investment.BUSINESS or charge > business_left):
            raise ValidationError(f"The {charge:,.2f} withdrawal charge also leaves {investment.name}, and only "
                                  f"{max(own_left if investment.holder != Investment.BUSINESS else business_left, Decimal('0')):,.2f} would be left to pay it. "
                                  "Take out less, or choose standard to the bank, which is free.")
    words = f"{'Put into' if putting_in else 'Taken out of'} {investment.name}"
    entry = None
    if business and mine:
        from .services import post as post_cash
        if putting_in:
            gather(rows=others, place=place, unit=unit, key=key, fund=investment.name, user=user, occurred_at=_moment(day))
        entry = post_cash(unit=unit, method=place, amount=-mine if putting_in else amount, kind="INVESTMENT",
                          reference=f"{words}{' from' if putting_in else ' to'} {PLACE_WORDS[place]}"[:160], key=f"investment:{key}",
                          user=user, occurred_at=_moment(day), branch=resolve_branch(), journal=False)
    own_part = amount - mine if business and putting_in else Decimal("0")
    note = str(note or "").strip()
    if taking:
        # The owner takes the business's money out of its places into their own account: not a cost, so profit stays
        # as it is; the business's money goes down by it. Undoing the deposit puts it back (see undo()).
        from .services import post as post_cash
        for m, u, v in taking:
            post_cash(unit=u, method=m, amount=-v, kind="DRAWING", key=f"{TAKEN}{key}:{m}:{u}"[:180], user=user, occurred_at=_moment(day),
                      reference=f"Taken by you into your own account, {investment.name}, from {PLACE_WORDS[m]}"[:160], branch=resolve_branch())
        took = sum((v for *_, v in taking), Decimal("0"))
        rest = amount - took
        note = (f"{note} · {took:,.2f} of it was the business's money ({_spread(taking)}), taken by you"
                + (f"; {rest:,.2f} your own" if rest else "")).lstrip(" ·")
    if own_part:
        note = (f"{note} · your own money put into the business" if not mine else
                f"{note} · {own_part:,.2f} of it is your own money put into the business").lstrip(" ·")
    movement = InvestmentMovement.objects.create(investment=investment, kind=kind, amount=amount, business_amount=amount if business else Decimal("0"),
                                                 whose=source, occurred_on=day, source=(place if mine else CAPITAL) if business else OWNER, entry=entry,
                                                 reference=str(reference or "").strip().upper()[:120], note=note[:1000],
                                                 purchase=purchase, speed=speed, branch=resolve_branch(), idempotency_key=key, created_by=user)
    if into:
        from .services import post as post_cash
        landed = post_cash(unit=into_unit, method=into, amount=amount, kind="OPENING", key=f"investment:{key}", user=user, occurred_at=_moment(day),
                           reference=f"Your own money from {investment.name}, put into the business in {PLACE_WORDS[into]}"[:160],
                           branch=resolve_branch())
        InvestmentMovement.objects.filter(pk=movement.pk).update(entry=landed, note=(f"{note} · put into the business, in {PLACE_WORDS[into]}").lstrip(" ·")[:1000])
        movement.refresh_from_db()
    if business:
        if putting_in:
            lines = [("1400", amount, 0)] + ([(cash_code(place), 0, mine)] if mine else []) + ([("3000", 0, own_part)] if own_part else [])
            where = ", ".join(part for part in (mine and f"{mine:,.2f} from {PLACE_WORDS[place]}", own_part and f"{own_part:,.2f} your own money put in") if part)
            words_in = f"{words}: the business's money ({where})"
        else:
            lines, words_in = paired(cash_code(place), "1400", amount), f"{words}: the business's money, back to {PLACE_WORDS[place]}"
        post_journal(key=f"{MOVED}:{movement.pk}", description=words_in[:255], lines=lines, branch=movement.branch, date=day, user=user)
    audit(movement, user, f"{words}: {amount} ({'the business' + chr(39) + 's money' if business else 'own money'}"
                          f"{f', {own_part} of it own money' if own_part else ''})")
    if charge:
        _charge(movement, charge, user, business=charge_business)
    return movement


TAKEN_BY_OWNER = "TAKEN"  # MoveInput's source: the business's money taken out for the owner themselves


@transaction.atomic
def take_for_owner(*, investment, user, amount, key, occurred_on=None, reference="", note="", speed="", charge=None):
    """The business's money taken out of its account for the owner themselves (2026-12-21, owner: taking money out of the
    business's account offered only its drawer, till or bank). It leaves the business: Dr 3000 / Cr 1400, not a cost, so
    profit stays as it is, and no drawer, till or bank changes. Undone like any other movement."""
    lock_business()
    done = InvestmentMovement.objects.filter(idempotency_key=key).first()
    if done:
        return done
    investment = Investment.objects.select_for_update().get(pk=investment.pk)
    if investment.removed_at:
        raise ValidationError(f"{investment.name} was removed. Add it again to record money in it.")
    amount, day, speed = _amount(amount), _day(occurred_on), str(speed or "").upper()
    if speed not in SPEEDS:
        raise ValidationError("Choose how the money was taken out: standard to the bank (free), standard to the phone, or instant (each with a charge).")
    charge = Decimal("0") if speed not in CHARGES else CHARGES[speed] if charge in (None, "") else money(charge)
    if charge < 0:
        raise ValidationError("The withdrawal charge cannot be below zero.")
    holds = max(business_value(investment), Decimal("0"))
    if amount + charge > holds:
        raise ValidationError(f"{investment.name} only holds {holds:,.2f} of the business's money as far as the app knows"
                              + (f", and the {charge:,.2f} charge leaves it too. Take out less." if charge and amount <= holds
                                 else ". If the statement shows more, record the interest first."))
    movement = InvestmentMovement.objects.create(investment=investment, kind=InvestmentMovement.WITHDRAWAL, amount=amount, business_amount=amount,
                                                 whose=BUSINESS_MONEY, occurred_on=day, reference=str(reference or "").strip().upper()[:120],
                                                 note=f"{str(note or '').strip()} · taken by you".lstrip(" ·")[:1000], speed=speed,
                                                 branch=resolve_branch(), idempotency_key=key, created_by=user)
    post_journal(key=f"{MOVED}:{movement.pk}", description=f"Taken by the owner from {investment.name}"[:255], lines=paired("3000", "1400", amount),
                 branch=movement.branch, date=day, user=user)
    audit(movement, user, f"{investment.name}: {amount} of the business's money taken by the owner")
    if charge:
        _charge(movement, charge, user, business=True)
    return movement


TO_FLOAT = "agency-float:"  # the key of money taken out into the M-Pesa agency's float, and of its top-up there


@transaction.atomic
def into_agency_float(*, investment, user, amount, source, key, occurred_on=None, reference="", note="", speed="", charge=None):
    """Money taken out straight into the M-Pesa agency's float (2026-12-16, owner: 20,000 taken out for float was also
    left in the till as if waiting to be invested again, because the form had no float to send it to). One record does
    both: the account goes down and the float goes up through the open shift, as a top-up. The owner's own money is
    money from outside the business; the business's own passes through "other money" in the same moment, so no place is
    left holding it, and the agency owes it back to that part like any other part's money. Undoing it undoes both."""
    from apps.mpesa.models import MpesaSession
    from apps.mpesa.services import post_transaction
    from .money_mode import business_parts
    lock_business()
    label = f"{TO_FLOAT}{key}"[:100]
    done = InvestmentMovement.objects.filter(idempotency_key=label).first()
    if done:
        return done
    if _day(occurred_on) != timezone.localdate():
        raise ValidationError("Money goes into the float through today's M-Pesa shift, so the date must be today.")
    shift = MpesaSession.objects.filter(status=MpesaSession.OPEN).order_by("-opened_at").first()
    if not shift:
        raise ValidationError("No M-Pesa shift is open. Open today's shift first: the float goes up through it, so its count stays right.")
    business = str(source or OWNER).upper() == BUSINESS_MONEY
    part = next((p for p in ("SHOP", "CYBER") if p in business_parts()), None) if business else None
    if business and not part:
        raise ValidationError("Choose the cash drawer, till or bank: this business has no other part whose money could go into the float.")
    words = f"{str(note or '').strip()} · into the M-Pesa agency's float".lstrip(" ·")
    movement = move(investment=investment, user=user, kind=InvestmentMovement.WITHDRAWAL, amount=amount, source=BUSINESS_MONEY if business else OWNER,
                    place="OTHER" if business else None, unit=part, key=label, occurred_on=occurred_on, reference=reference, note=words,
                    speed=speed, charge=charge)
    post_transaction(session=shift, transaction_type="FLOAT_TOPUP", transaction_amount=movement.amount, user=user, idempotency_key=label,
                     paid_by=f"{part}:OTHER" if business else "OUTSIDE", notes=f"Taken out of {investment.name}")
    return movement


def _out_of_float(movement, user, reason):
    """Undoing money taken out into the float: its top-up is undone first, while its shift is still open."""
    from apps.mpesa.models import MpesaSession, MpesaTransaction
    from apps.mpesa.services import reverse_transaction
    top_up = MpesaTransaction.objects.filter(idempotency_key=movement.idempotency_key, reversal__isnull=True).select_related("session").first()
    if not top_up:
        return
    if top_up.session.status != MpesaSession.OPEN:
        raise ValidationError("This money went into the M-Pesa agency's float in a shift that has closed, so it can no longer be undone.")
    reverse_transaction(original=top_up, user=user, idempotency_key=f"undo:{top_up.pk}:{TO_FLOAT}", reason=reason, allow_investment=True)


STANDARD, PHONE, INSTANT = "STANDARD", "PHONE", "INSTANT"
SPEEDS = {"", STANDARD, PHONE, INSTANT}
# What CIC takes for a withdrawal, besides the amount. Standard to the bank is free; standard straight to the mobile
# phone costs 13 (2026-12-17, owner: CIC had 13 less than the app after 10,000 was sent to the phone).
CHARGES = {PHONE: Decimal("13"), INSTANT: Decimal("100")}


def _charge(withdrawal, amount, user, business=False):
    """The charge of an instant withdrawal or one to the phone: it leaves the fund with its withdrawal, from the owner's own money; in the
    business's account (``business``) it is the business's cost, a fee from its money in the account."""
    words = f"{'Phone' if withdrawal.speed == PHONE else 'Instant'} withdrawal charge ({withdrawal.amount:,.2f} taken out)"
    if business:
        charge = InvestmentMovement.objects.create(investment=withdrawal.investment, kind=InvestmentMovement.FEE, amount=amount,
                                                   business_amount=amount, whose=BUSINESS_MONEY, occurred_on=withdrawal.occurred_on,
                                                   charge_of=withdrawal, reference=withdrawal.reference, note=f"{words}, the business's cost",
                                                   branch=withdrawal.branch, idempotency_key=f"{withdrawal.idempotency_key}:charge"[:100],
                                                   created_by=user)
        book_earned(charge, user)
        audit(charge, user, f"{words}: {amount}")
        return charge
    charge = InvestmentMovement.objects.create(investment=withdrawal.investment, kind=InvestmentMovement.WITHDRAWAL, amount=amount,
                                               business_amount=Decimal("0"), whose=OWNER, source=OWNER, occurred_on=withdrawal.occurred_on,
                                               charge_of=withdrawal, reference=withdrawal.reference, note=f"{words}, paid from my own money",
                                               branch=withdrawal.branch, idempotency_key=f"{withdrawal.idempotency_key}:charge"[:100],
                                               created_by=user)
    audit(charge, user, f"{words}: {amount}")
    return charge


@transaction.atomic
def pay_supplier(*, investment_id, purchase, amount, key, user, reference="", via=None, occurred_at=None):
    """Stock paid for with investment money. The business's money in it pays first: taken out as the business's and
    paid on to the supplier, so it is the business's money put back into stock. Any rest is the owner's own money,
    taken out to the owner and paid on as the owner's own ("Owner's own money"). The till, drawer and bank are untouched."""
    from apps.tenancy.permissions import has_business_permission
    from .services import pay_purchase, purchase_outstanding
    from .supplier_settlement import owner_pays
    lock_business()
    if not user or not has_business_permission(user, "accounting.add_investmentmovement"):
        raise ValidationError("You are not allowed to take money out of investments. Pay from cash, M-Pesa or bank instead.")
    investment = Investment.objects.filter(pk=investment_id).first()
    if not investment:
        raise ValidationError("Choose which investment the money comes out of.")
    amount = _amount(amount)
    if amount > purchase_outstanding(purchase):
        raise ValidationError("Payment exceeds what is still owed to the supplier for this receipt.")
    receipt = purchase.receipt.receipt_number
    supplier = purchase.supplier.name if purchase.supplier_id else "the supplier"
    day = timezone.localtime(occurred_at).date() if occurred_at else None
    note = f"To pay {supplier} for stock {receipt}"
    business = min(amount, max(business_value(investment), Decimal("0")))
    own = amount - business
    if own > own_value(investment):
        raise ValidationError(f"{investment.name} only holds {value(investment):,.2f} as far as the app knows. "
                              "If the statement shows more, record the interest first.")
    paid = None
    if business:
        # Taken out to "other money" and paid straight on, so no place changes: only the investment and the debt go down.
        move(investment=investment, user=user, kind=InvestmentMovement.WITHDRAWAL, amount=business, source=BUSINESS_MONEY, place="OTHER",
             key=f"{key}:investment", occurred_on=day, reference=reference or receipt, note=note, purchase=purchase)
        paid = pay_purchase(purchase=purchase, amount=business, method="OTHER", key=key, user=user, reference=reference or receipt, occurred_at=occurred_at)
    if own:
        own_key = f"{key}-own" if business else key
        move(investment=investment, user=user, kind=InvestmentMovement.WITHDRAWAL, amount=own, key=f"{own_key}:investment",
             occurred_on=day, reference=reference or receipt, note=note, purchase=purchase)
        paid = owner_pays(purchase=purchase, amount=own, key=own_key, user=user, reference=reference or receipt, occurred_at=occurred_at,
                          words=f"Owner's own money from {investment.name} to pay {supplier} for {receipt}")
    return paid


def value_on(investment, day):
    """What the app expects the investment held at the end of a day: everything recorded on or before it. A statement
    dated earlier than today is compared with this, so money put in or taken out after its date does not count."""
    return sum((SIGN[m.kind] * m.amount for m in _live(investment).filter(occurred_on__lte=day)), Decimal("0"))


def month_end(day):
    import calendar
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


@transaction.atomic
def record_statement(*, investment, user, key, balance=None, interest=None, occurred_on=None, note="", predicted=None, gross=None,
                     reference=""):
    """What a statement shows, given either way:
    - balance: the balance on the statement's date. Compared with what the app expects held that day (money put in or
      taken out after the date does not count), the difference is interest (or fees, if lower).
    - interest: the interest the statement says was earned for a month (below zero for fees or a loss), counted on the
      month's last day (or the given date, or today while the month is still running).
    """
    lock_business()
    existing = InvestmentMovement.objects.filter(idempotency_key=key).first()
    if existing:
        return existing
    investment = Investment.objects.select_for_update().get(pk=investment.pk)
    if (balance in (None, "")) == (interest in (None, "")):
        raise ValidationError("Enter either the balance on the statement or the interest it shows, not both.")
    if interest not in (None, ""):
        earned = money(interest)
        if not earned:
            raise ValidationError("Enter the interest the statement shows, above zero (or below zero for fees).")
        day = min(month_end(occurred_on or timezone.localdate()), timezone.localdate())
        if investment.fund and day != month_end(day):
            raise ValidationError(f"{investment.name} gets its interest at the end of the month: {day:%B}'s is recorded once {month_end(day):%-d %B} has come.")
        taken = _live(investment).filter(SETTLES, occurred_on__year=day.year, occurred_on__month=day.month).first()
        if taken:
            raise ValidationError(f"Interest for {day:%B %Y} is already recorded ({taken.amount:,.2f} on {taken.occurred_on:%d %b}). "
                                  "Undo it first if it was wrong.")
        balance = value_on(investment, day) + earned
        if balance < 0:
            raise ValidationError(f"{investment.name} held {value_on(investment, day):,.2f} then; fees cannot be more than that.")
    else:
        balance, day = money(balance), _day(occurred_on)
        if balance < 0:
            raise ValidationError("A statement balance cannot be below zero.")
    expected = value_on(investment, day)
    difference = balance - expected
    if not difference:
        raise ValidationError(f"The statement agrees with the app: {investment.name} held {balance:,.2f} on {day:%d %b %Y}. Nothing to record.")
    if investment.fund and interest in (None, ""):
        day = _credited_on(investment, day, difference)
        balance = value_on(investment, day) + difference
    kind = InvestmentMovement.INTEREST if difference > 0 else InvestmentMovement.FEE
    amount = abs(difference)
    # The app's own prediction for the same date is kept beside it, so each statement shows how close the estimate was.
    from .investment_interest import estimate
    # predicted: {net, since} worked out for this account's share of a real account kept as several (app_balance).
    guess = predicted or estimate(investment, today=day)
    # All of what it earned (or lost) is the business's: its profit, kept in the investment as the business's money.
    # In the owner's own account it is the owner's own, out of the business's books.
    own = investment.holder == Investment.OWN
    movement = InvestmentMovement.objects.create(investment=investment, kind=kind, amount=amount, business_amount=Decimal("0") if own else amount,
                                                 whose=OWNER if own else BUSINESS_MONEY, occurred_on=day,
                                                 note=str(note or "").strip(), statement_balance=balance, branch=resolve_branch(),
                                                 predicted_interest=guess["net"] if guess else None,
                                                 predicted_since=guess["since"] if guess else None,
                                                 gross=gross if kind == InvestmentMovement.INTEREST else None, reference=str(reference or "")[:120],
                                                 idempotency_key=key, created_by=user)
    words = f"{'Interest earned on' if kind == InvestmentMovement.INTEREST else 'Fees or loss on'} {investment.name}"
    audit(movement, user, f"{words}: {amount} (statement {balance} on {day})")
    if not own:
        book_earned(movement, user)
    return movement



def _credited_on(investment, day, difference):
    """The month end on which a fund that adds interest only then credited ``difference``, seen on a balance of ``day``.
    Anything else is not interest and is refused: money sent, taken out or moved that the app has wrong would be
    counted as profit or a loss (2026-12-12, the owner: "block the loop holes which make it disalign")."""
    end = day if day == month_end(day) else day.replace(day=1) - timedelta(days=1)
    off = (f"{investment.name} shows {abs(difference):,.2f} {'more' if difference > 0 else 'less'} than the app has recorded, and it is not interest: ")
    from .fund_rates import FUNDS
    then = f" Use “Check with {FUNDS.get(investment.fund, {}).get('short', 'the fund')}” to say what it was."
    if difference < 0:
        raise ValidationError(off + "money was taken out, or never reached the fund." + then)
    paid = _live(investment).filter(SETTLES, occurred_on__gte=end).order_by("-occurred_on").first()
    if paid:
        raise ValidationError(off + f"interest is added only at the end of a month, and {paid.occurred_on:%B}'s is already recorded." + then)
    if not _live(investment).filter(occurred_on__lte=end).exists():
        raise ValidationError(off + "interest is added only at the end of a month, and the account held nothing at the last one." + then)
    return end


def same_fund_account(investment):
    """The app's accounts that are one real account at the fund: those following the same fund with the same account
    number (blank matches blank), e.g. "CIC MMF" (own) and "CIC MMF BUSINESS ACCOUNT", both one CIC account. An account
    that follows no fund is only itself."""
    if not investment.fund:
        return [investment]
    return list(Investment.objects.filter(fund=investment.fund, account_number=investment.account_number, removed_at__isnull=True)
                .order_by("pk"))


def app_balance(investment, balance, today=None):
    """What the fund's own app shows for the real account, read against the app's records: the difference is the
    interest the fund credited at the last month end (a money market fund adds interest only then; money put in or
    taken out since is in both figures).

    The interest is shared between whose money earned it, day by day over the month: the business's money (to the
    business's account) and the owner's own (to the owner's account), wherever in the real account it sat. Returns
    {day, expected, balance, interest, predicted, since, parts: [{investment, name, amount}], warning}."""
    from .investment_interest import estimate_for, sides
    today = today or timezone.localdate()
    accounts = same_fund_account(investment)
    balance = money(balance)
    if balance < 0:
        raise ValidationError("The balance cannot be below zero.")
    expected = sum((value_on(a, today) for a in accounts), Decimal("0"))
    interest = balance - expected
    day = today if today == month_end(today) else today.replace(day=1) - timedelta(days=1)
    # The month starts after the last interest before it (interest recorded for a later month does not count, so a
    # past month can be shared out again).
    earned = [m.occurred_on for a in accounts for m in _live(a).filter(SETTLES, occurred_on__lt=day)]
    since = max(earned) if earned else min((m.occurred_on for a in accounts for m in _live(a)), default=day)
    since = min(since, day)
    # Money-days of each side over the month the interest is for (it is added only at month end, so within the month
    # each shilling earns the same for each day it is there), from the day the fund counts each record.
    business_days, own_days = sides(accounts, since + timedelta(days=1), day)
    business_target = max((a for a in accounts if a.holder == Investment.BUSINESS), key=lambda a: business_value(a), default=None)
    own_target = max((a for a in accounts if a.holder == Investment.OWN), key=lambda a: value(a), default=None)
    total_days = business_days + own_days
    # What the app predicted for the whole real account, worked out as the fund does, shared the same way.
    guess = estimate_for(accounts, today=day, since=since)
    predicted = guess["net"] if guess else None

    def share(amount):
        if not business_target or not own_target or not total_days:
            return [(business_target or own_target or investment, amount)]
        to_business = (amount * business_days / total_days).quantize(Decimal("0.01"))
        return [(business_target, to_business), (own_target, amount - to_business)]
    split_up = share(interest)
    predicted_parts = {a.pk: amount for a, amount in share(predicted)} if predicted is not None else {}
    warning = ""
    if not interest:
        warning = "This is what the app already has: no interest to record."
    elif interest < 0:
        warning = (f"The fund shows {-interest:,.2f} less than the app's records. Usually a withdrawal has not been recorded here, "
                   "or a deposit recorded here has not reached the fund yet.")
    elif predicted and not (predicted / 2 <= interest <= predicted * 2):
        warning = (f"That is {interest:,.2f} of interest, but about {predicted:,.2f} was expected. A deposit or withdrawal may "
                   "be missing here, or not have reached the fund yet.")
    return {"day": day, "expected": expected, "balance": balance, "interest": interest, "predicted": predicted, "since": since,
            "parts": [{"investment": a.pk, "name": a.name, "amount": amount, "predicted": predicted_parts.get(a.pk)}
                      for a, amount in split_up if amount], "warning": warning}


MOVED = "investment-business"  # the business's money moved between a place and the investment
EARNED = "investment-interest"  # interest or fees: the business's profit, in the business's money in the investment
OWNER_HELD = "investment-earned"  # 2026-10-31 only: interest counted as profit but held as the owner's money (3000)


def book_earned(movement, user=None):
    """Interest a statement showed goes into profit and into the business's money in the investment; fees or a loss come
    out of both. Counted on the statement's date, or today when that month's books are closed."""
    from .models import FinancialPeriod
    day = movement.occurred_on
    if FinancialPeriod.objects.filter(start__lte=day, end__gte=day, closed=True).exists():
        day = timezone.localdate()
    name = movement.investment.name
    if movement.kind == InvestmentMovement.INTEREST:
        lines, words = paired("1400", "4910", movement.amount), f"Interest earned on {name}, kept in it as the business's money"
    else:
        lines, words = paired("6200", "1400", movement.amount), f"Fees or loss on {name}, from the business's money in it"
    return post_journal(key=f"{EARNED}:{movement.pk}", description=words[:255], lines=lines, branch=movement.branch, date=day, user=user)


def _reverse(key, user, reason, undo_key):
    """Reverses the journal posted under ``key`` (if any, and not reversed yet), in its own month unless that month is closed."""
    from .models import FinancialPeriod
    journal = JournalEntry.objects.filter(source_key=key).first()
    if not journal or JournalEntry.objects.filter(reversal_of=journal).exists():
        return
    day = journal.posting_date
    if FinancialPeriod.objects.filter(start__lte=day, end__gte=day, closed=True).exists():
        day = timezone.localdate()
    reverse_journal(journal, user=user, reason=reason, date=day, key=undo_key)


@transaction.atomic
def book_earnings():
    """Interest and fees recorded before they counted as the business's are counted once: profit, and the business's
    money in the investment. Those counted on 2026-10-31 as held by the owner (3000) are moved to the investment."""
    live = InvestmentMovement.objects.filter(kind__in=[InvestmentMovement.INTEREST, InvestmentMovement.FEE], reversed_at__isnull=True,
                                             investment__holder=Investment.BUSINESS)
    booked = {int(key.rpartition(":")[2]) for key in JournalEntry.objects.filter(source_key__startswith=f"{EARNED}:").values_list("source_key", flat=True)
              if key.rpartition(":")[2].isdigit()}
    missing = [pk for pk in live.values_list("pk", flat=True) if pk not in booked]
    if not missing:
        return
    lock_business()
    for movement in live.filter(pk__in=missing).select_related("investment").order_by("occurred_on", "pk"):
        _reverse(f"{OWNER_HELD}:{movement.pk}", None, "Interest is the business's money in the investment", f"{OWNER_HELD}-moved:{movement.pk}")
        InvestmentMovement.objects.filter(pk=movement.pk).update(business_amount=movement.amount, whose=BUSINESS_MONEY)
        book_earned(movement)


@transaction.atomic
def undo(*, movement, user, reason):
    """A movement recorded by mistake: the investment's value follows, the business's money goes back to its place, and
    interest or fees it put into profit come out."""
    lock_business()
    settle_books()
    movement = InvestmentMovement.objects.select_for_update(of=("self",)).select_related("investment").get(pk=movement.pk)
    reason = str(reason or "").strip()
    if not reason:
        raise ValidationError("Say why this is being undone.")
    if movement.reversed_at:
        return movement
    if movement.idempotency_key.startswith(TO_FLOAT):
        _out_of_float(movement, user, reason)
    pair = _transfer_pair(movement)
    if pair:
        # One half of money moved between two accounts: both halves are undone together, the money going back first.
        out, came = pair
        if value(came.investment) - came.amount < 0 or (came.business_amount and business_value(came.investment) - came.business_amount < 0):
            raise ValidationError(f"Money has since been taken out of {came.investment.name}. Undo that first.")
        InvestmentMovement.objects.filter(pk__in=[out.pk, came.pk]).update(reversed_at=timezone.now(), reverse_reason=reason)
        base = out.idempotency_key.removeprefix(MOVE).removesuffix(":out")
        _reverse(f"{MOVE_BOOKS}{base}"[:180], user, reason, f"{MOVE_BOOKS}undo:{base}"[:180])
        audit(out, user, f"Move from {out.investment.name} to {came.investment.name} undone: {reason}")
        movement.refresh_from_db()
        return movement
    partner = _partner(movement)
    if partner and not partner.reversed_at:
        # One half of "the business's money is in here": both halves go together, the owner's half first.
        own, business = (movement, partner) if movement.whose == OWNER else (partner, movement)
        InvestmentMovement.objects.filter(pk=own.pk).update(reversed_at=timezone.now(), reverse_reason=reason)
        undo(movement=business, user=user, reason=reason)
        movement.refresh_from_db()
        return movement
    for charge in movement.charges.filter(reversed_at__isnull=True):
        InvestmentMovement.objects.filter(pk=charge.pk).update(reversed_at=timezone.now(), reverse_reason=f"Its withdrawal was undone: {reason}")
        _reverse(f"{EARNED}:{charge.pk}", user, reason, f"{EARNED}-undo:{charge.pk}")
    if SIGN[movement.kind] > 0 and value(movement.investment) - movement.amount < 0:
        raise ValidationError("Money has since been taken out of this investment. Undo that first.")
    mine = movement.business_amount or Decimal("0")
    if SIGN[movement.kind] > 0 and mine and business_value(movement.investment) - mine < 0:
        raise ValidationError("The business's money has since been taken out of this investment. Undo that first.")
    InvestmentMovement.objects.filter(pk=movement.pk).update(reversed_at=timezone.now(), reverse_reason=reason)
    # The business's money goes back where it was, and interest or fees leave profit, in the month they were counted.
    if movement.whose == BUSINESS_MONEY and movement.entry_id and not CashEntry.objects.filter(reversal_of=movement.entry).exists():
        reverse_cash(entry=movement.entry, user=user, reason=reason, allow_investment=True)
    # Your own money taken out into the business: it leaves the drawer, till or bank it went into.
    if movement.whose == OWNER and movement.kind == InvestmentMovement.WITHDRAWAL and movement.entry_id \
            and not CashEntry.objects.filter(reversal_of=movement.entry).exists():
        reverse_cash(entry=movement.entry, user=user, reason=reason, allow_investment=True)
    if movement.whose == BUSINESS_MONEY:
        ungather(movement.idempotency_key, user, reason)
    # The business's money the owner took into their own account goes back to the places it was taken from: profit
    # taken with "Invest what was sold" (2026-11-28 way, sold:<key>:own) or put in with the business's money in it.
    base = (movement.idempotency_key.removeprefix(SOLD).removesuffix(":own")
            if movement.idempotency_key.startswith(SOLD) and movement.idempotency_key.endswith(":own") else movement.idempotency_key)
    if movement.whose == OWNER and movement.kind == InvestmentMovement.DEPOSIT:
        for entry in CashEntry.objects.filter(source_key__startswith=f"{TAKEN}{base}:", kind="DRAWING", reversal_of__isnull=True):
            if not CashEntry.objects.filter(reversal_of=entry).exists():
                reverse_cash(entry=entry, user=user, reason=reason, allow_investment=True)
    if movement.idempotency_key.startswith(SOLD):
        # The commission taken out of the M-Pesa agency for it goes back there once neither half is invested.
        base = movement.idempotency_key.removeprefix(SOLD).rsplit(":", 1)[0]
        if not InvestmentMovement.objects.filter(idempotency_key__startswith=f"{SOLD}{base}:", reversed_at__isnull=True).exists():
            from apps.mpesa.commission import put_back
            put_back(base, user, reason)
    uncover([movement.idempotency_key, f"claim:{movement.pk}", f"{movement.idempotency_key}{GATHERED}", f"{movement.idempotency_key}{OWN_PART}"], user, reason)
    for prefix in (MOVED, EARNED, OWNER_HELD, OWN_EXTRA):
        _reverse(f"{prefix}:{movement.pk}", user, reason, f"{prefix}-undo:{movement.pk}")
    movement.refresh_from_db()
    return movement


@transaction.atomic
def claim(*, movement, user, place, amount=None, note=""):
    """Money first recorded as the owner's own that was really the business's (all of it, or ``amount`` of it): it
    left ``place`` (the cash drawer, till, bank or other money) on the day it was put in, so that place goes down and
    the business's money in the investment goes up by it, on that day (today when that day is closed). Undone like
    any business money put in."""
    from .ledger import cash_code
    from .models import DailyClosing, FinancialPeriod
    from .services import post as post_cash
    from .money_check import _drawer
    lock_business()
    movement = InvestmentMovement.objects.select_for_update(of=("self",)).select_related("investment").get(pk=movement.pk)
    place, unit = place_key(place)
    if place not in BUSINESS:
        raise ValidationError("Choose where the business's money came from: the cash drawer, Lipa na M-Pesa till, bank or other money.")
    if movement.kind != InvestmentMovement.DEPOSIT or movement.reversed_at or movement.whose == BUSINESS_MONEY or movement.purchase_id:
        raise ValidationError("Only money put in as your own, and not undone, can be marked as the business's.")
    amount = movement.amount if amount in (None, "") else _amount(amount)
    if amount > movement.amount:
        raise ValidationError(f"That is more than the {movement.amount:,.2f} put in.")
    if amount > own_value(movement.investment):
        raise ValidationError(f"Only {own_value(movement.investment):,.2f} of your own money is still in {movement.investment.name}: "
                              "money taken out since came from it. Mark less, or undo that first.")
    drawer = _drawer(place, unit)
    day = movement.occurred_on
    account_closed = DailyClosing.objects.filter(account__payment_method=place, date__gte=day).exists()
    if account_closed or FinancialPeriod.objects.filter(start__lte=day, end__gte=day, closed=True).exists():
        day = timezone.localdate()
    # Only what the place held of the business's money can have been the business's (2026-11-28, owner): the rest
    # stays the owner's own money.
    held = max(held_on(place, drawer or unit, day), Decimal("0"))
    if held <= 0:
        raise ValidationError(f"{PLACE_WORDS[place][0].upper()}{PLACE_WORDS[place][1:]} held none of the business's money on {day:%-d %b %Y}, "
                              "so all of it stays your own money.")
    amount = min(amount, held)
    words = f"Put into {movement.investment.name}: the business's money, from {PLACE_WORDS[place]}"
    entry = post_cash(unit=drawer or unit or "SHOP", method=place, amount=-amount, kind="INVESTMENT", reference=f"{words} (first recorded as own money)"[:160],
                      key=f"investment-claim:{movement.pk}", user=user, occurred_at=_moment(day), branch=movement.branch, journal=False)
    note = str(note or "").strip()
    InvestmentMovement.objects.filter(pk=movement.pk).update(
        whose=BUSINESS_MONEY, business_amount=amount, source=place, entry=entry,
        note=f"{movement.note} · the business's money{'' if amount == movement.amount else f' ({amount:,.2f} of it)'}{f': {note}' if note else ''}".lstrip(" ·")[:1000])
    post_journal(key=f"{MOVED}:{movement.pk}", description=words[:255], lines=paired("1400", cash_code(place), amount),
                 branch=movement.branch, date=day, user=user)
    audit(movement, user, f"{words}: {amount} (first recorded as own money)")
    movement.refresh_from_db()
    return movement


COVER = "investment-cover:"
COVER_WORDS = "not recorded there before"
# Until 2026-11-28 the business's money put in beyond what its place held was recorded as business money the place had
# that the app had not seen (an OPENING entry keyed investment-cover:<key>); extras_to_own() made all of it the owner's own.

def _held(method, unit):
    from .money_check import expected
    from .money_mode import separate_cash
    return expected(method, unit if method == "CASH" and separate_cash() else None)[0]


def held_on(method, unit, day):
    """What was sold and not invested yet in the place at the end of ``day``: what the app expects it held, less money
    taken out of an investment to spend (set_aside.py), which is not waiting to be invested again."""
    from .money_check import _entries
    from .money_mode import separate_cash
    from .set_aside import by_place
    one = unit if method == "CASH" and separate_cash() else None
    aside = sum((v for (m, u), v in by_place(_day_end(day)).items() if m == method and one in (None, u)), Decimal("0"))
    end = timezone.make_aware(datetime.combine(day, time.max)) if day != timezone.localdate() else None
    rows = _entries(method, unit if method == "CASH" and separate_cash() else None)
    return ((rows.filter(occurred_at__lte=end) if end else rows).aggregate(v=Sum("amount"))["v"] or Decimal("0")) - aside


GATHER = "investment-gathered:"
GATHERED = ":gathered"


def _places_held(at=None):
    """{(method, unit): amount} sold and not invested yet in the business's places at ``at`` (now when None), each part's
    share: money taken out of an investment to spend is left out (set_aside.py)."""
    from .set_aside import by_place
    rows = CashEntry.objects.filter(account__payment_method__in=BUSINESS)
    if at:
        rows = rows.filter(occurred_at__lte=at)
    held = {(m, u): v for m, u, v in rows.order_by().values_list("account__payment_method", "business_unit").annotate(v=Sum("amount"))}
    for key, v in by_place(at).items():
        held[key] = held.get(key, Decimal("0")) - v
    return {key: v for key, v in held.items() if v}


def _put_back(cap, day, method=None, unit=None):
    """Up to ``cap`` of the money taken out to spend and not spent by the end of ``day`` (only in ``method``'s place, when
    given), to go back into an investment: [(method, unit, amount)]."""
    from .set_aside import by_place
    if cap <= 0:
        return []
    return _capped([(m, u, v) for (m, u), v in by_place(_day_end(day)).items() if method in (None, m) and unit in (None, u)], cap)


def _with(rows, more):
    """``rows`` and ``more`` added together, one row for each place and part."""
    out = {(m, u): v for m, u, v in rows}
    for m, u, v in more:
        out[(m, u)] = out.get((m, u), Decimal("0")) + v
    return [(m, u, v) for (m, u), v in out.items()]


def _others(place, unit, at=None):
    """What every place other than ``place`` (the one the money is sent from) holds that was not invested yet:
    [(method, unit, amount)], each part's share of it. A place counts only when it holds money, its parts together
    (each part's own drawer is its own place when parts keep separate drawers); taking all of it brings each part's
    share to zero."""
    from .money_mode import separate_cash
    separate = separate_cash()
    groups = {}
    for (m, u), v in _places_held(at).items():
        groups.setdefault((m, u if m == "CASH" and separate else None), []).append((m, u, v))
    sent = (place, (unit if place == "CASH" and separate else None)) if place else None
    order = ["CASH", "MPESA", "BANK", "OTHER"]
    return [row for group, rows in sorted(groups.items(), key=lambda g: (order.index(g[0][0]), g[0][1] or ""))
            if group != sent and sum(v for *_, v in rows) > 0 for row in sorted(rows, key=lambda r: r[1])]


def _spread(rows):
    """"the cash drawer 3,290.00, the bank 500.00": how much of the business's money each place held."""
    by = {}
    for m, _, v in rows:
        by[m] = by.get(m, Decimal("0")) + v
    return ", ".join(f"{PLACE_WORDS[m]} {v:,.2f}" for m, v in by.items() if v > 0) or "nothing"


def _capped(rows, cap):
    """Only up to ``cap``, from the places' money in order (a part's share below zero is left as it is)."""
    left, out = money(cap), []
    for m, u, v in rows:
        take = min(v, left)
        if take > 0:
            out.append((m, u, take))
            left -= take
    return out


def gather(*, rows, place, unit, key, fund, user, occurred_at=None):
    """The business's money in its other places (``rows``, from _others()) goes into the investment with the money
    sent from ``place``: it is brought into that place as it goes in, so the drawer, till and bank are all emptied by
    one deposit. Each part's share leaves its own place, so each part still shows its own money. Returns the total."""
    from .ledger import cash_code
    from .services import post as post_cash
    total = sum((v for *_, v in rows), Decimal("0"))
    if total <= 0:
        return Decimal("0")
    branch, net = resolve_branch(), {}
    for m, u, v in rows:
        post_cash(unit=u, method=m, amount=-v, kind="INVESTMENT", key=f"investment:{key}:from:{m}:{u}"[:180], user=user, occurred_at=occurred_at,
                  reference=f"Put into {fund} with the rest of the business's money, sent from {PLACE_WORDS[place]}"[:160], branch=branch, journal=False)
        net[cash_code(m)] = net.get(cash_code(m), Decimal("0")) - v
    post_cash(unit=unit or "SHOP", method=place, amount=total, kind="INVESTMENT", key=f"investment:{key}{GATHERED}"[:180], user=user, occurred_at=occurred_at,
              reference=f"The business's money from its other places, sent to {fund} from here"[:160], branch=branch, journal=False)
    net[cash_code(place)] = net.get(cash_code(place), Decimal("0")) + total
    lines = [(code, v, 0) if v > 0 else (code, 0, -v) for code, v in net.items() if v]
    if lines:
        post_journal(key=f"{GATHER}{key}"[:180], description=f"The business's money brought together to put into {fund}"[:255], lines=lines,
                     branch=branch, date=timezone.localtime(occurred_at or timezone.now()).date(), user=user)
    return total


def ungather(key, user, reason):
    """Undoing the business's money put in puts what it took from the other places back where it was."""
    for entry in CashEntry.objects.filter(source_key__startswith=f"investment:{key}:", kind="INVESTMENT", reversal_of__isnull=True):
        if not CashEntry.objects.filter(reversal_of=entry).exists():
            reverse_cash(entry=entry, user=user, reason=reason, allow_investment=True)
    _reverse(f"{GATHER}{key}"[:180], user, reason, f"{GATHER}undo:{key}"[:180])


OWN_PART = ":own"  # extras_to_own(): investment-cover:<key>:own and investment:<key>:own
OWN_EXTRA = "investment-own-extra"  # its journal, investment-own-extra:<movement pk>


@transaction.atomic
def extras_to_own(user=None):
    """The business's money put in that was more than the business held (recorded until 2026-11-28 as business money the
    app had not seen: a starting-money entry keyed investment-cover:) becomes the owner's own money put in with it
    (2026-11-28, owner: "if anything is above, that is personal money invested"). For each deposit, the extra still
    counted (its cover less what was later found to be the other places' money, :gathered) leaves the business's money in the investment: the starting
    money is taken back out of the place and the place gets the same back from the investment, so every place, sales and
    profit stay exactly as they are; only the business's share of the investment (1400) and the owner's money (3000)
    go down. Extras with no deposit of their own (places once brought up to zero, less what already_invested() took off) go to
    the deposits made before them, newest first. Each deposit keeps its own record, so undoing it still undoes all of it.
    Runs once: a deposit already done is skipped. Returns [(movement, extra)]."""
    from .ledger import cash_code
    lock_business()
    live = CashEntry.objects.filter(source_key__startswith=COVER, reversal_of__isnull=True).exclude(
        pk__in=CashEntry.objects.filter(reversal_of__isnull=False).values("reversal_of")).select_related("account")
    deposits = list(InvestmentMovement.objects.filter(kind=InvestmentMovement.DEPOSIT, whose=BUSINESS_MONEY, reversed_at__isnull=True,
                                                      entry__isnull=False).select_related("investment", "entry").order_by("entry__occurred_at", "pk"))
    keyed = {m.idempotency_key: m for m in deposits}
    extras, loose = {}, []
    for entry in live:
        rest = entry.source_key[len(COVER):]
        if rest.endswith(OWN_PART):
            continue
        base = rest.removesuffix(GATHERED)
        movement = next((m for m in deposits if f"claim:{m.pk}" == base), None) if base.startswith("claim:") else keyed.get(base)
        if movement:
            extras.setdefault(movement.pk, [movement, entry.account.payment_method, entry.business_unit, Decimal("0")])[3] += entry.amount
        else:
            loose.append(entry)
    left = sum((e.amount for e in loose), Decimal("0"))
    if left > 0:
        # Money with no deposit of its own goes to the deposits made before it that left the places short, newest
        # first, each up to the business's money it put in; it is taken back from the place that got the most of it.
        placed = {}
        for e in loose:
            where = (e.account.payment_method, e.business_unit)
            placed[where] = placed.get(where, Decimal("0")) + e.amount
        method, unit = max(placed, key=placed.get)
        left, last = min(left, placed[(method, unit)]), max(e.occurred_at for e in loose)
        for movement in reversed([m for m in deposits if m.entry.occurred_at <= last and m.pk not in extras]):
            take = min(left, movement.business_amount or Decimal("0"))
            if take > 0:
                extras[movement.pk] = [movement, method, unit, take]
                left -= take
            if left <= 0:
                break
    done, branch = [], resolve_branch()
    for movement, method, unit, extra in extras.values():
        key = movement.idempotency_key
        if extra <= 0 or CashEntry.objects.filter(source_key=f"{COVER}{key}{OWN_PART}"[:180]).exists():
            continue
        extra = min(extra, movement.business_amount or Decimal("0"))
        at, fund = movement.entry.occurred_at, movement.investment.name
        if _closed(at, method, unit):
            at = timezone.now()
        post(unit=unit or "SHOP", method=method, amount=-extra, kind="OPENING", key=f"{COVER}{key}{OWN_PART}"[:180], user=user, occurred_at=at,
             reference=f"Not the business's money after all: your own, put into {fund} with it"[:160],
             reason="More than the business held is the owner's own money", branch=branch)
        post(unit=unit or "SHOP", method=method, amount=extra, kind="INVESTMENT", key=f"investment:{key}{OWN_PART}"[:180], user=user, occurred_at=at,
             reference=f"Your own money in what was put into {fund}, not the business's"[:160], branch=branch, journal=False)
        post_journal(key=f"{OWN_EXTRA}:{movement.pk}", description=f"Put into {fund}: {extra:,.2f} of it was the owner's own money, not the business's"[:255],
                     lines=paired(cash_code(method), "1400", extra), branch=movement.branch, date=timezone.localtime(at).date(), user=user)
        InvestmentMovement.objects.filter(pk=movement.pk).update(
            business_amount=(movement.business_amount or Decimal("0")) - extra,
            note=f"{movement.note} · {extra:,.2f} of it is your own money: more than the business held".lstrip(" ·")[:1000])
        audit(movement, user, f"{extra} of {movement.amount} put into {fund} is the owner's own money: more than the business held")
        done.append((movement, extra))
    return done


def _closed(at, method, unit):
    """True when a cash entry can no longer be posted at ``at`` in that place (its day or month is closed)."""
    from .models import CashAccount, DailyClosing, FinancialPeriod
    day = timezone.localtime(at).date()
    account = CashAccount.objects.filter(business_unit=unit or "SHOP", payment_method=method).first()
    return (FinancialPeriod.objects.filter(start__lte=day, end__gte=day, closed=True).exists()
            or bool(account and DailyClosing.objects.filter(account=account, date__gte=day).exists()))


def uncover(keys, user, reason):
    """Undoing business money put in also undoes the starting-money entries recorded with it (investment-cover:)."""
    for entry in CashEntry.objects.filter(source_key__in=[f"{COVER}{k}"[:180] for k in keys], reversal_of__isnull=True):
        if not CashEntry.objects.filter(reversal_of=entry).exists():
            reverse_cash(entry=entry, user=user, reason=reason)


ALREADY = f"{COVER}already:"


@transaction.atomic
def already_invested(*, method, fund, user=None, day=None):
    """The owner says the money the app expects in a place (all of it) is not there: it is already in an investment,
    whose business money is already right. Each part's share of the place is brought to zero, recorded as business money
    already in the investment that the app had counted in the place as well. It only takes away what was counted twice:
    the investment, sales and profit do not change. Returns the entries made ([] when the place already holds nothing)."""
    from .money_check import _entries
    lock_business()
    day = day or timezone.localdate()
    made = []
    rows = _entries(method).values_list("business_unit").annotate(v=Sum("amount"))
    for unit, held in sorted(rows):
        if not held:
            continue
        made.append(post(unit=unit, method=method, amount=-held, kind="OPENING", key=f"{ALREADY}{day}:{method}:{unit}"[:180], user=user,
                         reference=f"Money in {PLACE_WORDS[method]} that was already in {fund}"[:160],
                         reason=f"Already in {fund}: the owner says {PLACE_WORDS[method]} holds none of it", branch=resolve_branch()))
    return made


SWITCH = "business-money-in"


def place_key(key):
    """(place, unit) from a key of business_places(): "MPESA", or "CASH-SHOP" for one part's own cash drawer."""
    place, _, unit = str(key or "").upper().partition("-")
    return place, (unit or None)


def business_places():
    """Every place the business's money is expected in, with how much: one row per cash drawer when each part keeps
    its own. [{"key", "method", "unit", "label", "expected"}]. Every place the business uses is listed, even one the app
    expects empty: the business's money put in may be more than a place is expected to hold."""
    from .money_check import places
    return [{"key": f"{row['method']}-{row['unit']}" if row["unit"] else row["method"], "method": row["method"], "unit": row["unit"],
             "label": row["label"], "expected": row["expected"],
             # What of it was taken out of an investment to spend, and what was sold and not invested yet.
             "to_spend": row["to_spend"], "sold": row["expected"] - row["to_spend"]} for row in places()]


PUT = "business-money-put"


@transaction.atomic
def business_money_in(*, investment, user, amounts, key, occurred_on=None):
    """The business's money put into the investment from several places at once: ``amounts`` {place: amount}, each up
    to what the app expects in that cash drawer, till, bank or other money. Each is a deposit of the business's money
    from that place, like any other: the place goes down, the fund goes up by exactly that much and the business's money
    in it with it. Nothing is taken off the owner's own money. Sales and profit do not change.

    (Until 2026-11-04 this recorded money already in the fund as a pair, in as the business's and out as the owner's
    own, which left the total unchanged; those pairs stay as they were and switch_half() still knows them.)"""
    lock_business()
    if InvestmentMovement.objects.filter(idempotency_key__startswith=f"{PUT}:{key}:").exists():
        return investment
    rows = [(str(name).upper(), _amount(amount)) for name, amount in (amounts or {}).items() if amount not in (None, "", 0, "0")]
    if not rows:
        raise ValidationError("Enter how much of the business's money you put in from each place.")
    for name, amount in rows:
        place, unit = place_key(name)
        if place not in BUSINESS:
            raise ValidationError("Choose the cash drawer, Lipa na M-Pesa till, bank or other money.")
    # Every place holding the business's money not invested yet is put in from, so all of it goes in.
    named = {(place, unit if place == "CASH" else None) for place, unit in (place_key(name) for name, _ in rows)}
    from .money_mode import separate_cash
    for m, u, _ in _others(None, None, _day_end(_day(occurred_on))):
        group = (m, u if m == "CASH" and separate_cash() else None)
        if group not in named and (m, None) not in named:
            raise ValidationError(f"Put in from {PLACE_WORDS[m]} too: everything sold and not invested yet goes in together.")
    for place_name, amount in rows:
        place, unit = place_key(place_name)
        move(investment=investment, user=user, kind=InvestmentMovement.DEPOSIT, amount=amount, source=BUSINESS_MONEY, place=place, unit=unit,
             key=f"{PUT}:{key}:{place_name}", occurred_on=occurred_on, alone=True)
    return investment


def switch_half(movement):
    """'business' or 'own' when the movement is one half of a business_money_in() pair (money already in the fund marked
    as the business's: the total does not change), else None."""
    head, _, _place = movement.idempotency_key.rpartition(":")
    half = head.rpartition(":")[2]
    return half if movement.idempotency_key.startswith(f"{SWITCH}:") and half in ("business", "own") else None


def _partner(movement):
    """The other half of a business_money_in() pair, if this movement is one half."""
    head, _, place = movement.idempotency_key.rpartition(":")
    base, _, half = head.rpartition(":")
    if not movement.idempotency_key.startswith(f"{SWITCH}:") or half not in ("business", "own"):
        return None
    return InvestmentMovement.objects.filter(idempotency_key=f"{base}:{'own' if half == 'business' else 'business'}:{place}").first()


@transaction.atomic
def remove(*, investment, user, reason):
    """An investment account recorded by mistake: everything in it is undone, newest first, and the account no longer
    shows. Its history is kept, never deleted."""
    lock_business()
    investment = Investment.objects.select_for_update().get(pk=investment.pk)
    reason = str(reason or "").strip()
    if not reason:
        raise ValidationError("Say why this investment is being removed.")
    if investment.removed_at:
        return investment
    live = list(_live(investment).select_related("purchase__receipt").order_by("-occurred_on", "-pk"))
    paid = next((m for m in live if m.purchase_id), None)
    if paid:
        raise ValidationError(f"{investment.name} paid for stock {paid.purchase.receipt.receipt_number}. "
                              "Undo that supplier payment first, then remove the investment.")
    for movement in live:
        undo(movement=movement, user=user, reason=f"{investment.name} removed: {reason}")
    Investment.objects.filter(pk=investment.pk).update(removed_at=timezone.now(), removed_reason=reason, fund="")
    investment.refresh_from_db()
    audit(investment, user, f"Investment account {investment.name} removed: {reason}")
    return investment


SEPARATED = "Investment money kept apart from the business"


@transaction.atomic
def settle_books():
    """Records from before investment money was kept apart from the business, separated once: every journal they
    posted is reversed, money they moved into or out of the till, drawer, bank or "other" money is taken back out of
    it (so those places hold only the business's own money), and each record stays as the owner's own. Money taken
    out to pay a supplier becomes the owner's own money paying that supplier, so the supplier stays paid. Money moved
    through the M-Pesa agency stays as the agency recorded it: on the agency side it was already the owner's money
    coming in or going out. Afterwards there is nothing left to do."""
    _separate()
    book_earnings()  # then interest and fees count in profit


def _separate():
    from django.db.models import Q
    from .models import CashEntry
    pending = InvestmentMovement.objects.filter(whose="").filter(Q(business_amount__isnull=True) | ~Q(business_amount=0)
                                                | (Q(kind__in=[InvestmentMovement.DEPOSIT, InvestmentMovement.WITHDRAWAL]) & ~Q(source=OWNER)))
    if not pending.exists():
        return
    lock_business()
    for m in pending.select_related("investment", "entry__account", "purchase__receipt", "purchase__supplier").order_by("occurred_on", "pk"):
        if not m.reversed_at:
            for journal in JournalEntry.objects.filter(Q(source_key__in=[f"investment:{m.pk}", f"investment-share:{m.pk}"])
                                                       | Q(source_key__startswith=f"investment-reshare:{m.pk}:"), reversal_of__isnull=True):
                if not JournalEntry.objects.filter(reversal_of=journal).exists():
                    reverse_journal(journal, user=None, reason=SEPARATED, key=f"investment-apart:{journal.pk}")
            entry = m.entry
            if entry and not CashEntry.objects.filter(reversal_of=entry).exists():
                if m.purchase_id and m.kind == InvestmentMovement.WITHDRAWAL:
                    supplier = m.purchase.supplier.name if m.purchase.supplier_id else "the supplier"
                    post(unit=entry.business_unit, method=entry.account.payment_method, amount=entry.amount, kind="OPENING",
                         reference=f"Owner's own money from {m.investment.name} to pay {supplier} for {m.purchase.receipt.receipt_number}"[:160],
                         key=f"owner-pays:{m.idempotency_key.removesuffix(':investment')}", reason=SEPARATED, branch=entry.branch)
                reverse_cash(entry=entry, user=None, reason=SEPARATED, allow_investment=True)
        changes = {"business_amount": Decimal("0")}
        if m.kind in (InvestmentMovement.DEPOSIT, InvestmentMovement.WITHDRAWAL) and m.source != OWNER:
            first = "from" if m.kind == InvestmentMovement.DEPOSIT else "into"
            changes.update(source=OWNER, note=f"{m.note} · first recorded {first} {WORDS.get(m.source, m.source)}; kept apart from the business".lstrip(" ·")[:1000])
        InvestmentMovement.objects.filter(pk=m.pk).update(**changes)


SOLD = "sold:"  # invest_sold(): its two deposits, sold:<key>:own and sold:<key>:business
TAKEN = "profit-taken:"  # the profit taken out of a place to the owner's own account, profit-taken:<key>:<place>:<part>


def split(at=None, whole=False):
    """The business's money not invested yet (what its drawer, till and bank hold, less money taken out of an investment to
    spend, set_aside.py; ``whole`` keeps that in), split into what the goods sold had cost, which stays the business's to buy the stock again, and the profit, which is the owner's to take.

    The cash book is read in order. Money from a sale brings its goods' cost (each payment carries its share of the
    sale's cost) and the profit on it; services and commission are all profit. Running costs paid out come off the
    profit; suppliers paid come off the cost (the stock is bought again); profit taken comes off the profit; anything
    else (loans, money put into or back from an investment, starting money) is the business's money, on the cost side.
    When one side runs below zero, the other covers it, so the two always add up to what the places hold.
    {"held", "cost", "profit", "gross_profit", "running_costs"}: the last two since the places were last emptied."""
    rows = CashEntry.objects.filter(account__payment_method__in=BUSINESS)
    if at:
        rows = rows.filter(occurred_at__lte=at)
    cost = profit = gross = spent = Decimal("0")
    for kind, amount, cogs in rows.order_by("occurred_at", "pk").values_list("kind", "amount", "cogs").iterator():
        if kind == "INCOME":
            cost += cogs
            profit += amount - cogs
            gross += amount - cogs
        elif kind == "EXPENSE":
            profit += amount
            spent -= amount
        elif kind == "DRAWING":
            profit += amount
        else:
            cost += amount
        if cost < 0 < profit:
            profit, cost = profit + cost, Decimal("0")
        elif profit < 0 < cost:
            cost, profit = cost + profit, Decimal("0")
        if cost + profit <= 0:
            gross = spent = Decimal("0")
    if not whole:
        from .set_aside import by_place
        cost -= sum(by_place(at).values(), Decimal("0"))  # taken back from an investment, it came in on the cost side
        if cost < 0 < profit:
            profit, cost = profit + cost, Decimal("0")
    held = cost + profit
    if held <= 0:
        return {"held": held, "cost": held, "profit": Decimal("0"), "gross_profit": Decimal("0"), "running_costs": Decimal("0")}
    # Above zero in all, neither side is left below zero by the covering above.
    return {"held": held, "cost": cost, "profit": profit, "gross_profit": gross, "running_costs": spent}


def _bucket(cost, profit, kind, amount, cogs):
    """One cash-book line into (cost, profit), as split() reads them; one side below zero is covered by the other."""
    if kind == "INCOME":
        cost, profit = cost + cogs, profit + amount - cogs
    elif kind in ("EXPENSE", "DRAWING", "EARNED"):
        profit += amount
    else:
        cost += amount
    if cost < 0 < profit:
        profit, cost = profit + cost, Decimal("0")
    elif profit < 0 < cost:
        cost, profit = cost + profit, Decimal("0")
    return cost, profit


def business_split():
    """All of the business's money (its drawer, till and bank and its money in investments) split the way split() does:
    what the goods sold had cost (the money that buys the stock again) and the profit, with the interest its
    investments earned (less fees) counted in the profit. Money moved between a place and an investment is the same
    money, so it is left out; stock paid from an investment comes off the cost. {"total", "cost", "profit", "interest",
    "in_investments": {"cost", "profit"}} where in_investments is the part kept in investments (the rest is in places)."""
    rows = CashEntry.objects.filter(account__payment_method__in=BUSINESS).exclude(kind="INVESTMENT")
    lines = [(at, pk, kind, amount, cogs) for at, pk, kind, amount, cogs in
             rows.values_list("occurred_at", "pk", "kind", "amount", "cogs").iterator()]
    # The business's share of each interest or fee (none in the owner's own accounts), even in an account that has
    # since become the owner's own: the business's interest moved out of it with its money.
    earned = InvestmentMovement.objects.filter(kind__in=(InvestmentMovement.INTEREST, InvestmentMovement.FEE), reversed_at__isnull=True)
    interest = Decimal("0")
    for day, pk, kind, amount in earned.values_list("occurred_on", "pk", "kind", "business_amount"):
        signed = SIGN[kind] * (amount or Decimal("0"))
        interest += signed
        lines.append((timezone.make_aware(datetime.combine(day, time.max)), -pk, "EARNED", signed, Decimal("0")))
    # The owner putting their own money into the business's account (Cr 3000) adds to the business's money, on the cost
    # side like any money put in; the owner taking it to their own account (Dr 3000) comes off the profit.
    for day, pk, debit, credit in _owner_moves():
        lines.append((timezone.make_aware(datetime.combine(day, time.max)), -10**9 - pk, "DRAWING" if debit else "OTHER",
                      credit - debit, Decimal("0")))
    cost = profit = Decimal("0")
    for *_, kind, amount, cogs in sorted(lines, key=lambda line: (line[0], line[1])):
        cost, profit = _bucket(cost, profit, kind, amount, cogs)
    places = split(whole=True)
    kept = {"cost": cost - max(places["cost"], Decimal("0")), "profit": profit - places["profit"]}
    if kept["cost"] < 0 < kept["profit"]:
        kept = {"cost": Decimal("0"), "profit": kept["profit"] + kept["cost"]}
    elif kept["profit"] < 0 < kept["cost"]:
        kept = {"cost": kept["cost"] + kept["profit"], "profit": Decimal("0")}
    # Money taken out to spend is already out: not the business's money any more (owner 2026-12-22). It came in on the cost side.
    from .set_aside import by_place
    cost, profit = _bucket(cost, profit, "TAKEN_OUT", -sum(by_place().values(), Decimal("0")), Decimal("0"))
    return {"total": cost + profit, "cost": cost, "profit": profit, "interest": interest, "in_investments": kept}


def _owner_moves():
    """[(day, line pk, debit, credit)]: the owner's money (3000) put into or taken from the business's money in its
    investments, through an account (money put in beyond what the places held, own money put into the business's
    account, money moved between the business's and the owner's accounts), less any undone."""
    from .models import JournalLine
    live = JournalLine.objects.filter(account__code="3000", entry__reversal_of__isnull=True, entry__reversal__isnull=True).filter(
        models_q(entry__source_key__startswith=f"{MOVED}:") | models_q(entry__source_key__startswith=MOVE_BOOKS))
    return list(live.values_list("entry__posting_date", "pk", "debit", "credit"))


def owner_moves_total():
    """(put in, taken) of _owner_moves(): the owner's money put into the business through its accounts, and taken out."""
    rows = _owner_moves()
    return sum((c for *_, c in rows), Decimal("0")), sum((d for _, _, d, _ in rows), Decimal("0"))


def has_own_account():
    """Whether the owner has an account of their own: then profit on what was sold goes there, not to the business's."""
    return Investment.objects.filter(removed_at__isnull=True, holder=Investment.OWN).exists()


@transaction.atomic
def invest_sold(*, business_fund, user, key, own_fund=None, occurred_on=None, commission_from="CASH", amount=None, profit=None):
    """Everything sold and not invested yet is invested in two parts (2026-12-29, owner: "when investing any business
    money, the profit goes to personal account and other cost of sale is what goes to the business account"): the profit
    into the owner's own account ``own_fund`` (taken out of the business, Dr 3000 / Cr place, profit unchanged) and the
    cost of the goods into the business's account ``business_fund``. This replaces the 2026-11-29 way of putting both into
    the business's account, which still applies to a business with no own account. Returns {"own": movement or None,
    "business": movement or None}.

    Commission kept in the M-Pesa agency's float or drawer is profit too: invested today, it comes out of the agency first
    (``commission_from``: CASH from its drawer, or FLOAT sent from the float). Invested on an earlier day, it stays there.

    ``amount`` and ``profit``: what was really sent to each account, when not exactly the cost and the profit held (people
    send round amounts). Less: the rest stays in the drawer, not invested yet. A cost amount above what was held is the
    owner's own money put into the business; profit can never be more than there is."""
    lock_business()
    done = {half: InvestmentMovement.objects.filter(idempotency_key=f"{SOLD}{key}:{half}").first() for half in ("own", "business")}
    if any(done.values()):
        return done
    if not business_fund or business_fund.holder != Investment.BUSINESS or business_fund.removed_at:
        raise ValidationError("Choose the business's account: the cost of what was sold goes there.")
    split_profit = has_own_account()
    if split_profit and (not own_fund or own_fund.holder != Investment.OWN or own_fund.removed_at):
        raise ValidationError("Choose your own account: the profit on what was sold goes there.")
    day = _day(occurred_on)
    at = _day_end(day)
    if day == timezone.localdate():
        from apps.mpesa.commission import take_out
        take_out(user=user, key=key, side=commission_from)
    now = split(at)
    if now["held"] <= 0:
        raise ValidationError("Nothing sold is waiting to be invested: the drawer, till and bank hold none of the business's money.")
    own = business = None
    if split_profit:
        most = max(money(now["profit"]), Decimal("0"))
        mine = most if profit in (None, "") else money(profit)
        if mine < 0 or mine > most:
            raise ValidationError(f"Only {most:,.2f} of what is waiting is profit: put that or less into {own_fund.name}.")
        cost = money(now["cost"]) if amount in (None, "") else money(amount)
        if mine > 0:
            own = move(investment=own_fund, user=user, kind=InvestmentMovement.DEPOSIT, amount=mine, with_business=True, rest_stays=True,
                       key=f"{SOLD}{key}:own", occurred_on=day, note="Profit on what was sold")
        note = "Cost of the goods sold: to buy the stock again"
    else:
        cost = money(now["held"]) if amount in (None, "") else money(amount)
        note = "What was sold: the cost of the goods and the profit, all the business's money"
    if cost > 0:
        left = [row for row in _others(None, None, at) if row[2] > 0]
        place, unit = (left[0][0], left[0][1]) if left else ("CASH", None)
        business = move(investment=business_fund, user=user, kind=InvestmentMovement.DEPOSIT, source=BUSINESS_MONEY, amount=cost,
                        rest_stays=split_profit or amount not in (None, ""), place=place, unit=unit, key=f"{SOLD}{key}:business",
                        occurred_on=day, note=note)
    return {"own": own, "business": business}


MOVE = "transfer:"  # transfer(): transfer:<key>:out from one account, transfer:<key>:in to the other
MOVE_BOOKS = "transfer-books:"  # its journal when the money changes hands: business to the owner's own, or the other way


def _transfer_pair(movement):
    """(out, in) when the movement is one half of a transfer() between two accounts, neither undone; else None."""
    key = movement.idempotency_key
    if not key.startswith(MOVE) or not key.endswith((":out", ":in")):
        return None
    base = key.rpartition(":")[0]
    out = InvestmentMovement.objects.filter(idempotency_key=f"{base}:out", reversed_at__isnull=True).select_related("investment").first()
    came = InvestmentMovement.objects.filter(idempotency_key=f"{base}:in", reversed_at__isnull=True).select_related("investment").first()
    return (out, came) if out and came else None


@transaction.atomic
def transfer(*, source, target, user, amount, whose, key, occurred_on=None, note="", make_own=False):
    """Money moved from one investment account to another (2026-11-28, owner: business and own money were in one CIC
    account; now the business has its own and its money moves there). ``whose`` is the money leaving ``source``; what
    arrives is whose ``target`` is (2026-11-29): the business's money into the owner's own account is the owner taking
    it, the owner's own into the business's account is the owner putting it into the business, and within one side
    nothing in the books changes. No place is touched. Recorded as money taken out of ``source`` and put into ``target`` on the same day,
    linked, so undoing one undoes both. ``make_own``: afterwards ``source`` becomes the owner's own account (only when
    no business money is left in it)."""
    lock_business()
    done = InvestmentMovement.objects.filter(idempotency_key=f"{MOVE}{key}:in").select_related("investment").first()
    if done:
        return done
    if source.pk == target.pk:
        raise ValidationError("Choose a different account to move the money to.")
    source = Investment.objects.select_for_update().get(pk=source.pk)
    target = Investment.objects.select_for_update().get(pk=target.pk)
    if source.removed_at or target.removed_at:
        raise ValidationError("That account was removed.")
    whose = str(whose or "").upper()
    if whose not in SOURCES:
        raise ValidationError("Say whose money is moving: the business's or your own.")
    business = whose == BUSINESS_MONEY
    amount, day = _amount(amount), _day(occurred_on)
    holds = business_value(source) if business else own_value(source)
    if amount > holds:
        raise ValidationError(f"{source.name} only holds {max(holds, Decimal('0')):,.2f} {'of the business' + chr(39) + 's money' if business else 'of your own money'} "
                              "as far as the app knows. If the statement shows more, record the interest first.")
    # What arrives is whose the account it goes into is (2026-11-29, owner: "business money can be moved to personal or
    # vise versa"): the business's money into the owner's own account is the owner taking it out of the business
    # (Dr 3000 / Cr 1400, profit unchanged); the owner's own into the business's account is the owner putting it into
    # the business (Dr 1400 / Cr 3000). A move within the same side changes nothing in the books.
    arrives = OWNER if target.holder == Investment.OWN else BUSINESS_MONEY
    words = "the business's money" if business else "your own money"
    then = {OWNER: "your own money", BUSINESS_MONEY: "the business's money"}[arrives]
    note = str(note or "").strip()
    share = amount if business else Decimal("0")
    branch = resolve_branch()
    out = InvestmentMovement.objects.create(investment=source, kind=InvestmentMovement.WITHDRAWAL, amount=amount, business_amount=share,
                                            whose=whose, occurred_on=day, source=OWNER if not business else "", branch=branch,
                                            note=f"Moved to {target.name}: {words}{f' · {note}' if note else ''}"[:1000],
                                            idempotency_key=f"{MOVE}{key}:out", created_by=user)
    changed = arrives != whose
    came = InvestmentMovement.objects.create(investment=target, kind=InvestmentMovement.DEPOSIT, amount=amount,
                                             business_amount=amount if arrives == BUSINESS_MONEY else Decimal("0"),
                                             whose=arrives, occurred_on=day, source=OWNER if arrives == OWNER else "", branch=branch,
                                             note=(f"Moved from {source.name}: {words}{f', now {then}' if changed else ''}{f' · {note}' if note else ''}")[:1000],
                                             idempotency_key=f"{MOVE}{key}:in", created_by=user)
    if changed:
        lines = paired("3000", "1400", amount) if business else paired("1400", "3000", amount)
        post_journal(key=f"{MOVE_BOOKS}{key}"[:180], description=(f"Taken by the owner: {source.name} to {target.name}" if business
                     else f"Put into the business by the owner: {source.name} to {target.name}")[:255], lines=lines, branch=branch, date=day, user=user)
    audit(came, user, f"Moved {amount} ({words}{f', now {then}' if changed else ''}) from {source.name} to {target.name}")
    if make_own:
        set_holder(investment=source, user=user, holder=Investment.OWN)
    return came


SPENT = "expense:"  # pay_cost(): its withdrawal, expense:<expense key>:investment


@transaction.atomic
def pay_cost(*, investment_id, user, key, amount, **expense):
    """A running cost (rent, wages, electricity…) paid straight from the business's account (2026-11-29, owner: "then i
    want to be able to pay rent, pay employer and so on"): the business's money is taken out to "other money" and paid
    on at once, so no place changes; the cost is recorded like any paid expense (``expense``: record_expense's details),
    so profit goes down by it. Cancelling the expense puts the money back into the account."""
    from apps.tenancy.permissions import has_business_permission
    from .services import record_expense
    lock_business()
    done = InvestmentMovement.objects.filter(idempotency_key=f"{SPENT}{key}:investment"[:100]).first()
    if done:
        return record_expense(user=user, key=key, amount=amount, method="OTHER", paid=True, **expense)
    if not user or not has_business_permission(user, "accounting.add_investmentmovement"):
        raise ValidationError("You are not allowed to take money out of investments. Pay from cash, M-Pesa or bank instead.")
    investment = Investment.objects.filter(pk=investment_id, removed_at__isnull=True).first()
    if not investment or investment.holder != Investment.BUSINESS:
        raise ValidationError("Choose the business's account the money comes out of.")
    amount = _amount(amount)
    if amount > business_value(investment):
        raise ValidationError(f"{investment.name} only holds {max(business_value(investment), Decimal('0')):,.2f} of the business's money "
                              "as far as the app knows. If the statement shows more, record the interest first.")
    paid = record_expense(user=user, key=key, amount=amount, method="OTHER", paid=True, **expense)
    move(investment=investment, user=user, kind=InvestmentMovement.WITHDRAWAL, amount=amount, source=BUSINESS_MONEY, place="OTHER",
         unit=paid.business_unit, key=f"{SPENT}{key}:investment"[:100], note=f"To pay: {paid.description}"[:1000])
    return paid


def cost_paid_from(expense):
    """The withdrawal from an investment that paid this expense, if it was paid that way and not undone."""
    return InvestmentMovement.objects.filter(idempotency_key=f"{SPENT}{expense.idempotency_key}:investment"[:100],
                                             reversed_at__isnull=True).select_related("investment").first()
