"""The notes and coins in the agency's drawer, kept as a running count while the shift is open (2026-12-17, owner: "a
place to see each note count and the coins … so that checking is easy instead of counting all the notes every time").

It starts from the notes counted when the shift opened. After each transaction that moves cash the operator enters only
the notes that came in or went out, and those are added to the count; what was entered is compared with the transaction
("track if what was recorded as deposit is what I have entered"). A full count of the drawer at any time starts it
again from what is really there.

Several transactions can be entered together, as one set of notes that adds up to all of them (2026-12-18, owner: ten
deposits one after the other, then their notes at once).

Nothing is stored twice: the count now = the last full count + the notes entered since. An entry stops counting by
itself when its transaction is reversed, and a corrected transaction asks for its notes again; of several entered
together only the change is asked for, as the other customers' notes are still in the drawer. A correction of the money
in operation (ADJUSTMENT) changes the records to match the drawer, so no notes move.
"""
from decimal import Decimal

from django.db import transaction
from rest_framework.exceptions import ValidationError

from apps.tenancy.permissions import is_employee
from apps.tenancy.transactions import lock_business

from .models import MpesaNoteCount, MpesaSession

ZERO = Decimal("0")
CUSTOMER = {"CUSTOMER_DEPOSIT", "CUSTOMER_WITHDRAWAL", "AIRTIME_SALE"}


def _changes(raw):
    """Notes in (+) and out (−) and the coins, checked, with what they add up to."""
    from .services import NOTES
    if not isinstance(raw, dict) or set(raw) - {str(note) for note in NOTES} - {"coins"}:
        raise ValidationError("Send how many of each note came in or went out, and the coins.")
    result, total = {}, ZERO
    for note in NOTES:
        try:
            pieces = int(str(raw.get(str(note)) or 0))
        except ValueError as exc:
            raise ValidationError(f"Enter a whole number of {note} notes.") from exc
        result[str(note)] = pieces
        total += note * pieces
    try:
        coins = Decimal(str(raw.get("coins") or 0))
        if not coins.is_finite():
            raise ArithmeticError
        coins = coins.quantize(Decimal("0.01"))
    except ArithmeticError as exc:
        raise ValidationError("Enter the coins as an amount.") from exc
    result["coins"] = str(coins)
    return result, total + coins


def _add(count, changes):
    return {key: str(Decimal(str(count.get(key) or 0)) + Decimal(str(value))) if key == "coins" else int(count.get(key) or 0) + int(value)
            for key, value in changes.items()}


def _pending(entries, since, entered):
    """The transactions that moved cash after the last full count whose notes were not entered: [[transaction, ...]].
    Float bought and its transaction cost leave the drawer together, so they are one."""
    from apps.accounting.models import Expense
    from .topup_cost import BROUGHT_IN, COST
    by_id = {entry.pk: entry for entry in entries}
    undone = {entry.reversal_of_id for entry in entries if entry.reversal_of_id}

    def counted_already(entry):
        # A correction of something recorded before the full count: its cash was in the drawer then.
        while entry.corrects_id and entry.corrects_id in by_id:
            entry = by_id[entry.corrects_id]
        return since is not None and entry.created_at <= since

    topups = [entry.pk for entry in entries if entry.transaction_type == "FLOAT_TOPUP"]
    costs = {f"paidfrom:{pk}:": int(key[len(COST):]) for pk, key in
             Expense.objects.filter(idempotency_key__in=[f"{COST}{pk}" for pk in topups]).values_list("pk", "idempotency_key")} if topups else {}
    groups = {}
    for entry in sorted(entries, key=lambda row: row.pk):
        if entry.pk in undone or entry.transaction_type in {"REVERSAL", "ADJUSTMENT"}:
            continue
        head = entry.pk
        if entry.idempotency_key.startswith(BROUGHT_IN):
            head = int(entry.idempotency_key[len(BROUGHT_IN):])
        elif entry.transaction_type == "EXPENSE":
            head = next((topup for prefix, topup in costs.items() if entry.idempotency_key.startswith(prefix)), entry.pk)
        groups.setdefault(head, []).append(entry)
    return [group for head, group in groups.items()
            if sum(entry.cash_delta for entry in group) and not any(entry.pk in entered for entry in group)
            and not counted_already(by_id.get(head, group[0]))]


def _together(row, by_id):
    """Whether the notes were entered for several customers' transactions at once (a correction counts with its original)."""
    heads = set()
    for pk in row.transactions:
        entry = by_id[pk]
        while (before := entry.reversal_of_id or entry.corrects_id) in by_id:
            entry = by_id[before]
        heads.add(entry.pk)
    return len(heads) > 1 and all(by_id[pk].transaction_type in CUSTOMER for pk in heads)


def _changed_since(row, by_id, entered):
    """What was reversed or corrected, after its notes were entered together with others': the entries that did it."""
    reversals = {entry.reversal_of_id: entry for entry in by_id.values() if entry.reversal_of_id}
    corrections = {entry.corrects_id: entry for entry in by_id.values() if entry.corrects_id}
    found = []
    for pk in row.transactions:
        while pk in reversals:
            found.append(reversals[pk])
            if pk not in corrections:
                break
            found.append(corrections[pk])
            pk = corrections[pk].pk
    return [entry for entry in found if entry.pk not in entered]


def _read(session):
    """(the count now or None, the cash it adds up to, what is pending, the entries since the last full count, when it was last touched)."""
    from .services import count_cash
    entries = list(session.transactions.all().order_by("pk"))
    undone = {entry.reversal_of_id for entry in entries if entry.reversal_of_id}
    rows = list(session.note_counts.order_by("pk"))
    base = next((row for row in reversed(rows) if row.full), None)
    if base:
        count, since = base.notes, base.created_at
    elif session.opening_cash_count or not session.opening_cash:
        count, since = session.opening_cash_count or {}, None
    else:
        return None, None, [], [], None  # opened with an amount and no notes: the drawer is counted once first
    count, _ = count_cash(count)
    by_id = {entry.pk: entry for entry in entries}
    live = [row for row in rows if not row.full and (base is None or row.pk > base.pk)
            and (not undone & set(row.transactions) or _together(row, by_id))]
    for row in live:
        count = _add(count, row.notes)
    total = sum((Decimal(key) * value for key, value in count.items() if key != "coins"), ZERO) + Decimal(str(count["coins"]))
    entered = {pk for row in live for pk in row.transactions}
    changed = []
    for row in live:
        row.due = row.expected  # what its notes should add up to, with what was corrected since
        group = _changed_since(row, by_id, entered)
        moved = sum((entry.cash_delta for entry in group), ZERO)
        entered |= {entry.pk for entry in group}
        if moved and row.total - row.expected == moved:
            row.due = row.total  # the notes were right all along: only the record was wrong
        elif moved:
            changed.append(group)
    last = live[-1] if live else base
    return count, total, [*_pending(entries, since, entered), *changed], live, last


def _pending_row(group):
    head = group[0]
    return {"ids": [entry.pk for entry in group], "type": head.transaction_type, "amount": head.amount,
            "cash": sum(entry.cash_delta for entry in group), "occurred_at": head.occurred_at}


def _customers(group):
    entry = group[0]
    return (entry.reversal_of or entry).transaction_type in CUSTOMER


def state(session, user):
    """For the desk. An employee is asked for the notes of each customer's transaction, but never shown the drawer's
    count or whether it agrees: they count it blind at the close."""
    from .services import session_balances
    count, total, pending, live, last = _read(session)
    if is_employee(user):
        return {"pending": [_pending_row(group) for group in pending if _customers(group)]}
    if count is None:
        return {"count": None, "pending": [], "differences": []}
    expected = session_balances(session)[0]
    waiting = sum((entry.cash_delta for group in pending for entry in group), ZERO)
    by_id = session.transactions.in_bulk()
    kinds = {pk: entry.transaction_type for pk, entry in by_id.items()}
    return {"count": count, "total": total, "expected": expected, "difference": total + waiting - expected,
            "updated_at": last.created_at if last else session.opened_at,
            "pending": [_pending_row(group) for group in pending],
            # Transactions whose notes were saved although they did not add up to it.
            "differences": [{"id": row.pk, "type": kinds.get(row.transactions[0], ""), "many": len(row.transactions) if _together(row, by_id) else 1, "expected": row.due, "entered": row.total, "at": row.created_at}
                            for row in live if row.total != row.due]}


def _open(session, user):
    from .services import on_shift
    session = MpesaSession.objects.select_for_update().get(pk=session.pk)
    if session.status != MpesaSession.OPEN:
        raise ValidationError("This shift is closed: its notes were counted at the close.")
    if not on_shift(user, session):
        raise ValidationError("You can only enter notes on your own shift.")
    return session


@transaction.atomic
def enter(*, session, user, transactions, changes, accept_difference=False):
    """The notes that came in or went out with one transaction, or with several together. They must add up to it, unless the operator says that is
    really what changed hands: then the difference is kept against it."""
    from .services import audit
    lock_business()
    session = _open(session, user)
    count, _, pending, live, _ = _read(session)
    if count is None:
        raise ValidationError("Count the drawer once first: this shift opened without its notes.")
    try:
        wanted = {int(pk) for pk in transactions or []}
    except (TypeError, ValueError) as exc:
        raise ValidationError("Say which transaction these notes are for.") from exc
    groups = [group for group in pending if {entry.pk for entry in group} <= wanted]
    if not wanted or {entry.pk for group in groups for entry in group} != wanted:
        if any(set(row.transactions) == wanted for row in live):
            return  # sent twice
        raise ValidationError("The transactions waiting for notes have changed: one was already entered, reversed, or counted with the whole drawer. Refresh the page and enter them again.")
    if is_employee(user) and not all(_customers(group) for group in groups):
        raise ValidationError("The business owner enters the notes for this.")
    notes, total = _changes(changes)
    expected = sum(entry.cash_delta for group in groups for entry in group)
    if total != expected and not accept_difference:
        raise ValidationError(f"The notes add up to {abs(total):,.2f}, but {abs(expected):,.2f} was recorded.")
    after = _add(count, notes)
    short = [key for key, value in after.items() if Decimal(str(value)) < 0]
    if short:
        names = " and ".join("coins" if key == "coins" else f"{int(key):,} notes" for key in short)
        raise ValidationError(f"More {names} went out than the count has. " + ("Enter them later, and tell the business owner." if is_employee(user)
                              else "Enter earlier transactions' notes first, or count the drawer."))
    row = MpesaNoteCount.objects.create(session=session, full=False, notes=notes, total=total, expected=expected,
                                        transactions=sorted(wanted), counted_by=user)
    if total != expected:
        audit("MPESA_NOTES_DIFFER", row, user, after={"entered": str(total), "recorded": str(expected), "transactions": row.transactions})


@transaction.atomic
def recount(*, session, user, cash_count):
    """The whole drawer counted: the running count starts again from it, and nothing before it is asked about."""
    from .services import audit, count_cash, session_balances
    lock_business()
    if is_employee(user):
        raise ValidationError("Only the business owner counts the drawer in the middle of the day; you count it when you close the shift.")
    session = _open(session, user)
    notes, total = count_cash(cash_count)
    row = MpesaNoteCount.objects.create(session=session, full=True, notes=notes, total=total, expected=session_balances(session)[0], counted_by=user)
    audit("MPESA_NOTES_COUNTED", row, user, after={"counted": str(total), "records": str(row.expected)})
    return row
