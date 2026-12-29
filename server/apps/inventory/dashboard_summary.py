"""The first thing the owner sees: every part of the business together, in plain figures.

Sales of products and services, M-Pesa and M-KOPA commission, what the sold items really cost, running costs and the profit or
loss they leave, today and since the business started; and the money the owner should be holding now (drawer, till,
bank), worked out step by step from the cash book, with what each part of the business brought into it. The M-Pesa
agency's cash and float are its money in operation and part of the business's money (the business's money now adds
them); they are never profit: only the commission it earns is. Parts the viewer may not see are None, never guessed."""
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import F, Sum
from django.utils import timezone

from .sold_summary import money_bridge, sold_since_start

ZERO = Decimal('0')
COMMISSION_BY = 5  # Safaricom has paid last month's commission by the 5th, so last month's profit is complete after it


def _next_month(day):
    return (day.replace(day=28) + timedelta(days=4)).replace(day=1)
# The agency counts by its commission and costs, never its cash or float; M-KOPA by the commission M-KOPA paid. Both
# commissions, like interest on investments, are the business's profit.
UNITS = ('SHOP', 'CYBER', 'MPESA', 'MKOPA')


def _figures(rows, units, profit_visible):
    from .dashboard import accrual_totals, whole
    total = accrual_totals(rows, whole(units, profit_visible))  # the whole business: with investment interest
    result = {'products': accrual_totals(rows, ['SHOP'])['revenue'] if 'SHOP' in units else None,
              'services': accrual_totals(rows, ['CYBER'])['revenue'] if 'CYBER' in units else None,
              'commission': accrual_totals(rows, ['MPESA'])['revenue'] if 'MPESA' in units else None,
              'mkopa_commission': accrual_totals(rows, ['MKOPA'])['revenue'] if 'MKOPA' in units else None,
              'sales': total['revenue']}
    if profit_visible:
        result.update(cost=total['cogs'], expenses=total['expenses'], stock_corrections=total['stock_corrections'], interest=total['interest'],
                      owed_profit=total['owed_profit'], profit=total['profit'])
    else:
        result.update(dict.fromkeys(['cost', 'expenses', 'stock_corrections', 'interest', 'owed_profit', 'profit']))
    return result


def _money():
    from apps.accounting.money_check import PARTS, places
    from apps.accounting.money_mode import money_mode, money_names
    found = places()
    parts = {key: sum((next(p['amount'] for p in place['parts'] if p['key'] == key) for place in found), ZERO) for _, key, _ in PARTS}
    brought = {}
    for place in found:
        for row in place['by_part']:
            brought[row['unit']] = brought.get(row['unit'], ZERO) + row['amount']
    return {'expected': sum((place['expected'] for place in found), ZERO), 'mode': money_mode(),
            'places': [{'key': place['key'], 'method': place['method'], 'unit': place['unit'], 'label': place['label'],
                        'expected': place['expected']} for place in found],
            'parts': [{'key': key, 'label': label, 'amount': parts[key]} for _, key, label in PARTS],
            'by_part': [{'unit': unit, 'label': money_names().get(unit, unit), 'amount': amount} for unit, amount in brought.items()]}


def agency_money(with_commission=False):
    """The M-Pesa agency's money in operation (cash in its drawer and float on its line), as last recorded on each
    outlet: the open shift as it stands, or else what the last shift closed with. The business's stock for the agency
    (like goods on the shelves): never profit; the commission it earns is. ``live`` is whether a shift is open; ``as_of`` is when the last closed shift closed when none is.
    ``with_commission`` adds the commission balance the app works out for each outlet. None when the business has no agency.
    Only the agency's own money, even with one drawer: the shop's and cyber's money is theirs."""
    from apps.mpesa.commission_learning import balance_now
    from apps.mpesa.models import MpesaOutlet, MpesaSession
    from apps.mpesa.services import session_balances
    cash = electronic_float = ZERO
    outlets = list(MpesaOutlet.objects.filter(active=True))
    if not outlets:
        return None
    live, as_of, commission = False, None, None
    for outlet in outlets:
        session = outlet.sessions.order_by('-opened_at', '-pk').first()
        if with_commission:
            value = balance_now(outlet.pk)['value']
            if value is not None:
                commission = (commission or ZERO) + value
        if not session:
            continue
        if session.status == MpesaSession.OPEN:
            in_drawer, on_line = session_balances(session)
            live = True
        else:
            in_drawer, on_line = session.closing_cash_actual or ZERO, session.closing_float_actual or ZERO
            if session.closed_at and (as_of is None or session.closed_at > as_of):
                as_of = session.closed_at
        cash, electronic_float = cash + in_drawer, electronic_float + on_line
    result = {'cash': cash, 'float': electronic_float, 'total': cash + electronic_float, 'live': live,
              'as_of': None if live or as_of is None else timezone.localtime(as_of)}
    if with_commission:
        result['commission_balance'] = commission
    return result


def _customers_owe():
    """What customers owe the business: sales not yet paid for and money lent not yet repaid."""
    from apps.accounting.models import JournalLine
    return JournalLine.objects.filter(account__code__in=['1100', '1150']).aggregate(v=Sum(F('debit') - F('credit')))['v'] or ZERO


def _bridge(rows, units, profit_visible):
    """The money bridge, from the total sold and earned to the business's money now. Only for a viewer who sees every
    part and its profit: the business's places hold every part's money, so a part on its own has no total to start from."""
    from .dashboard import accrual_totals, whole
    totals = accrual_totals(rows, whole(units, profit_visible))
    return money_bridge(totals["revenue"] + totals["interest"], totals["interest"])


def _last_month(rows, month, today, units, profit_visible):
    """Last month's figures. Complete once its M-Pesa commission is recorded (or, without the agency, or after the 5th,
    by when Safaricom has paid); until then it is "so far"."""
    figures = _figures(rows, units, profit_visible)
    commission_in = 'MPESA' not in units or bool(figures['commission'])
    return {'month': month, 'complete': commission_in or today.day > COMMISSION_BY, **figures}


def _open_hours():
    """When the business opens and closes each day (owner 2026-12-02: 9 am to 10 pm), from its settings; 9 to 22 if unset."""
    from apps.tenancy.context import organization_id
    from apps.tenancy.models import Organization
    settings = Organization.objects.filter(pk=organization_id()).values_list('settings', flat=True).first() or {}
    hours = settings.get('hours') or {}
    return int(hours.get('opens', 9)), int(hours.get('closes', 22))


def _today_pace(now):
    """Where today stands in the opening hours: the hours open so far and still to go, and whether the business is open."""
    opens, closes = _open_hours()
    hour = now.hour + now.minute / 60
    elapsed = min(max(hour - opens, 0), closes - opens)
    state = 'before' if hour < opens else 'closed' if hour >= closes else 'open'
    return {'opens': opens, 'closes': closes, 'state': state, 'hours_open': round(elapsed, 2),
            'hours_left': round(closes - opens - elapsed, 2), 'hours_total': closes - opens}


def _months(rows, units, profit_visible):
    """Every month since the first record, with its profit and the profit added up to the end of it."""
    from .dashboard import accrual_totals, whole
    if not profit_visible or not rows:
        return []
    month, last, total, result = min(row['date'] for row in rows).replace(day=1), timezone.localdate().replace(day=1), ZERO, []
    while month <= last:
        values = accrual_totals([row for row in rows if month <= row['date'] < _next_month(month)], whole(units, profit_visible))
        total += values['profit']
        result.append({'month': month, 'sales': values['revenue'], 'profit': values['profit'], 'interest': values['interest'],
                       'expenses': values['expenses'], 'total': total})
        month = _next_month(month)
    return result


def owner_summary(*, visible_units, profit_visible, permits, enabled=(), whole_business=False):
    from .dashboard import pnl_rows, whole
    units = [unit for unit in UNITS if unit in visible_units]
    if not units:
        return None
    today = timezone.localdate()
    # Everything ever recorded, records dated ahead included (commission is counted on its month's last day), so the
    # running total always shows where sales and profit have reached.
    rows = pnl_rows(date(1900, 1, 1), date(9999, 12, 31))
    rows = [row for row in rows if row['unit'] in whole(units, profit_visible)]
    money_allowed = permits('accounting.view_moneycheck')
    from apps.commerce.models import Sale, SaleItem
    channels = ([Sale.POS, Sale.ONLINE] if 'SHOP' in units else []) + ([Sale.CYBER] if 'CYBER' in units else [])
    sold = Sale.objects.filter(status='COMPLETED', channel__in=channels)
    first = today.replace(day=1)
    last_start = (first - timedelta(days=1)).replace(day=1)
    in_month = lambda start, end: [row for row in rows if start <= row['date'] < end]
    return {'since': min((row['date'] for row in rows), default=None),
            'today': _figures([row for row in rows if row['date'] == today], units, profit_visible),
            # The profit card (owner 2026-12-01): this month's profit so far, and last month's. Safaricom pays a month's
            # commission in the first days of the next (it is dated on that month's last day), so last month is
            # complete only after the 5th; until then it is "so far".
            'this_month': {'month': first, **_figures(in_month(first, _next_month(first)), units, profit_visible)},
            'last_month': _last_month(in_month(last_start, first), last_start, today, units, profit_visible),
            # The profit timeline: every month and the running total, and today against the opening hours.
            'months': _months(rows, units, profit_visible),
            'pace': _today_pace(timezone.localtime()),
            'all_time': {**_figures(rows, units, profit_visible), 'count': sold.count(),
                         'items_sold': SaleItem.objects.filter(sale__in=sold).aggregate(v=Sum('quantity'))['v'] or ZERO},
            # What was brought in since the start, by goods, services, commission and interest, from the same rows.
            'sold': sold_since_start(rows, units=units, enabled=set(enabled), profit_visible=profit_visible),
            'money': _money() if money_allowed else None,
            # Why the business's money is not the total brought in: from one to the other, from the cash book.
            'money_bridge': _bridge(rows, units, profit_visible) if money_allowed and profit_visible and whole_business else None,
            'agency': agency_money() if money_allowed and 'MPESA' in units else None,
            'customers_owe': _customers_owe() if money_allowed else None,
            # The profit since the start: how much of it went to the owner and how much is still held as money.
            'profit_where': _profit_where(rows, units) if money_allowed and profit_visible and whole_business else None}


def _profit_where(rows, units):
    from apps.accounting.business_statement import where_the_profit_is
    from .dashboard import accrual_totals, whole
    return where_the_profit_is(accrual_totals(rows, whole(units, True))['profit'])
