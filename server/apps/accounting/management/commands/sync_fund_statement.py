"""Lays a fund's statement over the app's records of the real account (fund_statement.py): each record takes the date
and transaction number the statement shows, charges and lumps are recorded to match, and the month's interest can be
shared out again from those dates.

    manage.py sync_fund_statement --business <id> --investment <id> --statement lines.json --from 2026-11-01 --to 2026-11-30
        [--app-balance 308588 --read-on 2026-12-01]   (interest credited at --to, shared out again)
        [--apply]                                      (without it nothing is recorded)

lines.json: [{"no": "16873857", "date": "2026-11-09", "kind": "DEPOSIT", "amount": "150000.00", "tax": "0"}, ...]
"""
import json
from datetime import date
from decimal import Decimal
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction


class Command(BaseCommand):
    help = "Make the app's records of a fund account match the fund's statement."

    def add_arguments(self, parser):
        parser.add_argument("--business", type=int, required=True)
        parser.add_argument("--investment", type=int, required=True)
        parser.add_argument("--statement", required=True)
        parser.add_argument("--from", dest="start", required=True)
        parser.add_argument("--to", dest="end", required=True)
        parser.add_argument("--app-balance", dest="app_balance")
        parser.add_argument("--read-on", dest="read_on")
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, business, investment, statement, start, end, app_balance, read_on, apply, **options):
        from apps.accounting import fund_statement
        from apps.accounting.investments import same_fund_account, shares, value_on
        from apps.accounting.models import Investment
        from apps.tenancy.context import organization_context
        from apps.tenancy.models import Organization
        org = Organization.objects.filter(pk=business).first()
        if not org:
            raise CommandError("No such business.")
        start, end = date.fromisoformat(start), date.fromisoformat(end)
        with open(statement) as handle:
            rows = [{**r, "date": date.fromisoformat(r["date"]), "amount": Decimal(r["amount"]), "tax": Decimal(r.get("tax") or "0")}
                    for r in json.load(handle)]
        out = self.stdout.write
        with organization_context(org):
            account = Investment.objects.filter(pk=investment).first()
            if not account:
                raise CommandError("No such investment in that business.")
            accounts = same_fund_account(account)

            def show(when):
                total = sum((value_on(a, end) for a in accounts), Decimal("0"))
                out(f"{when}: held at {end:%d %b} {total:,.2f}")
                for a in accounts:
                    split = shares(a)
                    out(f"  {a.name}: now {split['shop_value'] + split['owner_value']:,.2f} (business {split['shop_value']:,.2f}, own {split['owner_value']:,.2f})")

            with transaction.atomic():
                show("Before")
                found = fund_statement.plan(account, rows, start, end)
                for movement, line in found["redate"]:
                    moved = "" if movement.occurred_on == line["date"] else f"  {movement.occurred_on:%d %b} -> {line['date']:%d %b}"
                    out(f"  {line['no']} {movement.kind.lower():10} {movement.amount:>12,.2f} {movement.investment.name}{moved}")
                for withdrawal, line in found["charges"]:
                    out(f"  {line['no']} charge {line['amount']:,.2f} added to the withdrawal of {withdrawal.amount:,.2f} on {line['date']:%d %b}")
                for lump, lines in found["lumps"]:
                    out(f"  Lump {lump.amount:,.2f} on {lump.occurred_on:%d %b} becomes: " +
                        ", ".join(f"{l['no']} {'+' if l['kind'] == 'DEPOSIT' else '-'}{l['amount']:,.2f}" for l in lines))
                for line in found["left_lines"]:
                    out(self.style.WARNING(f"  On the statement only: {line['no']} {line['date']:%d %b} {line['kind'].lower()} {line['amount']:,.2f}"))
                for movement in found["left_records"]:
                    out(self.style.WARNING(f"  In the app only: {movement.occurred_on:%d %b} {movement.kind.lower()} {movement.amount:,.2f} "
                                           f"{movement.investment.name} (#{movement.pk})"))
                fund_statement.apply(found, user=org.owner, key=f"fund-stmt-{end:%Y-%m}")
                if app_balance:
                    seen = fund_statement.recount_interest(investment=account, user=org.owner, balance=Decimal(app_balance), month_end=end,
                                                           read_on=date.fromisoformat(read_on) if read_on else end,
                                                           key=f"fund-stmt-{end:%Y-%m}:interest")
                    out(f"  Interest credited {end:%d %b}: {seen['interest']:,.2f} (app predicted {seen['predicted'] or 0:,.2f}): " +
                        ", ".join(f"{p['name']} {p['amount']:,.2f}" for p in seen["parts"]))
                show("After")
                if not apply:
                    transaction.set_rollback(True)
                    out("Nothing recorded (add --apply to record it).")
                else:
                    out(self.style.SUCCESS("Recorded."))
