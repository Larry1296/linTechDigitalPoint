"""One month's profit, record by record (owner 2026-12-06: "tell me this was sold at this and gained this amount of
profit, this service was done and earned this amount, this investment attained this amount of interest, M-Pesa
attained this amount of commission, M-KOPA too: a specific breakdown, not generalising").

Built from the very rows the profit card adds up (dashboard.pnl_rows), so the lines always add up to the month's
profit to the cent. Every amount is what that record did to the profit: above zero it added, below zero it took off.
Goods and services are listed per item, with each sale under it; the rest (commission, interest, running costs, stock
found missing, returns, profit still owed on credit sales) one line per record, in the words the record was kept in."""
from datetime import date
from decimal import Decimal

from .dashboard import INVEST, REVENUE_UNIT, accrual_totals, pnl_rows, whole

ZERO = Decimal('0')
CENT = Decimal('0.01')
RETURNS = ('return', 'sale-return', 'refund', 'sale-note', 'return-cost')
CORRECTIONS = ('service-cost-fix', 'lot-cost', 'receipt-correction')
COMMISSION = ('commission', 'commission-earned', 'redate')

SECTIONS = [
    ('goods', 'Goods sold', 'Each item: what it was sold for, what it cost to buy, and the profit it left.'),
    ('services', 'Services done', 'Each service: what it was charged, what it used up, and what it earned.'),
    ('commission', 'M-Pesa commission', 'What Safaricom paid for the agency\'s work in the month.'),
    ('mkopa', 'M-KOPA commission', 'What M-KOPA paid for the phones sold.'),
    ('interest', 'Interest on investments', 'What the money kept in investments earned.'),
    ('returns', 'Goods returned and price changes', 'Sales taken back or their price changed: the profit they take off.'),
    ('owed', 'Credit sales', 'Profit in a sale counts when the customer pays: not paid yet takes it off, paid later adds it.'),
    ('expenses', 'Running costs', 'Each cost paid for running the business.'),
    ('corrections', 'Buying prices corrected', 'A cost entered wrongly on an item and put right: what it changed in the profit.'),
    ('stock', 'Stock found missing or extra', 'Stock counts that found less (takes off) or more (adds) than the books.'),
    ('other', 'Other records', 'Anything else recorded in the books for the month.'),
]


def _section(row):
    prefix = row.get('source', '').partition(':')[0]
    if row['field'] == 'owed_profit':
        return 'owed'
    if row['field'] == 'expenses':
        return 'expenses'
    if row['field'] == 'stock_corrections':
        return 'stock'
    if row['unit'] == INVEST:
        return 'interest'
    if prefix == 'sale':
        return 'goods' if row['unit'] == 'SHOP' else 'services' if row['unit'] == 'CYBER' else 'other'
    if prefix in RETURNS:
        return 'returns'
    if prefix in CORRECTIONS:
        return 'corrections'
    if row['unit'] == 'MPESA' or prefix in COMMISSION:
        return 'commission'
    if row['unit'] == 'MKOPA' or prefix == 'mkopa-commission':
        return 'mkopa'
    return 'other'


def _effect(row):
    """What the row did to the profit (pnl rows keep costs above zero)."""
    return -row['amount'] if row['field'] in ('cogs', 'expenses', 'stock_corrections', 'owed_profit') else row['amount']


def _items(rows, unit):
    """Per item sold in the month (goods or services), with each sale under it. The sale's own posted revenue and cost
    are the truth: item figures are taken from the sale's lines and any cent left over (rounding, a service's paper
    and ink) goes on the sale's biggest item, so the items add up exactly to what the books counted."""
    from apps.accounting.ledger import revenue_account
    from apps.commerce.models import Sale
    posted = {}
    for row in rows:
        pk = row['source'].partition(':')[2]
        if pk.isdigit():
            figures = posted.setdefault(int(pk), {'revenue': ZERO, 'cogs': ZERO, 'date': row['date']})
            figures[row['field']] = figures.get(row['field'], ZERO) + row['amount']
    sales = Sale.objects.filter(pk__in=posted).order_by('created_at', 'pk').prefetch_related('items__variant__product', 'items__allocations')
    accounts, items, itemised = {}, {}, set()
    for sale in sales:
        lines = []
        for item in sale.items.all():
            if item.variant_id not in accounts:
                accounts[item.variant_id] = REVENUE_UNIT.get(revenue_account(item.variant), 'SHOP')
            if accounts[item.variant_id] != unit:
                continue
            bought = sum((a.quantity * a.unit_cost for a in item.allocations.all()), ZERO)
            cost = bought if bought or item.variant.product.product_type != 'SERVICE' else item.cost
            lines.append({'item': item, 'revenue': item.net_amount, 'cogs': cost.quantize(CENT)})
        books = posted[sale.pk]
        if not lines:
            continue
        itemised.add(sale.pk)
        biggest = max(lines, key=lambda line: line['revenue'])
        for field in ('revenue', 'cogs'):
            biggest[field] += books.get(field, ZERO) - sum((line[field] for line in lines), ZERO)
        for line in lines:
            item = line['item']
            entry = items.setdefault(item.variant_id, {'name': str(item.variant.product) if item.variant.name in ('', 'Standard') else str(item.variant),
                                                        'quantity': ZERO, 'sold_for': ZERO, 'cost': ZERO, 'sales': []})
            entry['quantity'] += item.quantity
            entry['sold_for'] += line['revenue']
            entry['cost'] += line['cogs']
            entry['sales'].append({'date': books['date'], 'sale': sale.number, 'quantity': item.quantity, 'price': item.unit_price,
                                   'sold_for': line['revenue'], 'cost': line['cogs'], 'profit': line['revenue'] - line['cogs']})
    result = []
    for entry in items.values():
        entry['profit'] = entry['sold_for'] - entry['cost']
        entry['sales'].sort(key=lambda sale: sale['date'])  # same day: in the order they were made
        result.append(entry)
    # Sales whose items are no longer readable still count: their posted figures go on one line, never dropped.
    lost = [figures for pk, figures in posted.items() if pk not in itemised]
    if lost:
        sold, cost = sum((f.get('revenue', ZERO) for f in lost), ZERO), sum((f.get('cogs', ZERO) for f in lost), ZERO)
        result.append({'name': 'Other sales', 'quantity': None, 'sold_for': sold, 'cost': cost, 'profit': sold - cost, 'sales': []})
    result.sort(key=lambda entry: (-entry['profit'], entry['name']))
    return result


def _mkopa_phones(rows):
    """The phones each M-KOPA payment was for, and what it paid for each, when the payment was itemised."""
    from apps.mkopa.models import MkopaSale
    ids = [int(pk) for pk in (row['source'].partition(':')[2] for row in rows if row['source'].startswith('mkopa-commission:')) if pk.isdigit()]
    phones = {}
    for sale in MkopaSale.objects.filter(paid_by_id__in=ids).select_related('phone').order_by('sold_on', 'pk'):
        phones.setdefault(sale.paid_by_id, []).append({'phone': sale.phone.name, 'customer': sale.customer_name, 'sold_on': sale.sold_on,
                                                        'amount': sale.commission_received})
    return phones


def month_breakdown(month, *, units):
    """``month`` is any day in it. ``units`` are the parts the viewer may see (their profit must be visible)."""
    from apps.accounting.money_mode import part_names
    from .dashboard_summary import _next_month
    start = month.replace(day=1)
    end = date.fromordinal(_next_month(start).toordinal() - 1)
    parts = whole(units, True)
    rows = [row for row in pnl_rows(start, end) if row['unit'] in parts]
    names = part_names()
    grouped = {}
    for row in rows:
        grouped.setdefault(_section(row), []).append(row)
    sections = []
    for key, title, note in SECTIONS:
        found = grouped.get(key)
        if not found:
            continue
        section = {'key': key, 'title': title, 'note': note, 'total': sum((_effect(row) for row in found), ZERO)}
        if key in ('goods', 'services'):
            section['items'] = _items(found, 'SHOP' if key == 'goods' else 'CYBER')
            section['sold_for'] = sum((item['sold_for'] for item in section['items']), ZERO)
            section['cost'] = sum((item['cost'] for item in section['items']), ZERO)
        else:
            # One line per record (a shared cost is one line per part's share); a credit sale is one line for the
            # month, its last day of paying.
            lines = {}
            for row in found:
                line_key = (row['source'], row['unit'], None if key == 'owed' else row['date'])
                line = lines.setdefault(line_key, {'date': row['date'], 'about': row.get('about') or row['account'],
                                                   'part': names.get(row['unit']) if row['unit'] != INVEST else None, 'amount': ZERO})
                line['amount'] += _effect(row)
                line['date'] = max(line['date'], row['date'])
            if key == 'owed':
                for line in lines.values():
                    line['about'] += (': paid by the customer, so its profit came in' if line['amount'] > 0
                                      else ': not paid yet, its profit counts when the customer pays')
            if key == 'mkopa':
                phones = _mkopa_phones(found)
                for (source, _, _), line in lines.items():
                    pk = source.partition(':')[2]
                    line['phones'] = phones.get(int(pk), []) if source.startswith('mkopa-commission:') and pk.isdigit() else []
            section['lines'] = sorted((line for line in lines.values() if line['amount']), key=lambda line: (line['date'], line['about']))
        sections.append(section)
    totals = accrual_totals(rows, parts)
    return {'month': start, 'profit': totals['profit'], 'sold': totals['revenue'], 'sections': sections,
            # Always equal: the lines are the profit's own rows. Kept so a screen (and a test) can show it adds up.
            'adds_up': sum((section['total'] for section in sections), ZERO) == totals['profit']}
