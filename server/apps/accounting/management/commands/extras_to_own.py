"""The business's money put in beyond what the business held, recorded before 2026-11-28 as business money the app had
not seen, becomes the owner's own money put in with it (investments.extras_to_own). Places, sales and profit stay the
same; the business's share of each investment goes down and the owner's own goes up by the same.

    manage.py extras_to_own --business <id>            (shows what it would do)
    manage.py extras_to_own --business <id> --apply    (records it)
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction


class Command(BaseCommand):
    help = "Money put in beyond what the business held becomes the owner's own money."

    def add_arguments(self, parser):
        parser.add_argument("--business", type=int, required=True)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, business, apply, **options):
        from apps.accounting.investments import extras_to_own, shares
        from apps.accounting.models import Investment
        from apps.accounting.money_check import places
        from apps.tenancy.context import organization_context
        from apps.tenancy.models import Organization
        org = Organization.objects.filter(pk=business).first()
        if not org:
            raise CommandError("No such business.")

        def show(when):
            self.stdout.write(f"{when}: " + ", ".join(f"{p['label']} {p['expected']}" for p in places()))
            for investment in Investment.objects.filter(removed_at__isnull=True):
                split = shares(investment)
                self.stdout.write(f"  {investment.name}: business {split['shop_value']:,.2f}, own {split['owner_value']:,.2f}")

        with organization_context(org):
            with transaction.atomic():
                show(f"{org.name} before")
                done = extras_to_own(user=org.owner)
                for movement, extra in done:
                    self.stdout.write(f"  {movement.occurred_on} {movement.amount:,.2f} into {movement.investment.name}: {extra:,.2f} of it is own money")
                self.stdout.write(f"  In all {sum(extra for _, extra in done):,.2f} becomes own money.")
                show("After")
                if not apply:
                    transaction.set_rollback(True)
                    self.stdout.write("Nothing recorded (add --apply to record it).")
                else:
                    self.stdout.write(self.style.SUCCESS("Recorded."))
