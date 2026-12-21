"""A payment can never point at money taken out of another business's investment."""
from django.db import migrations
from apps.tenancy.guards import guard_migration


class Migration(migrations.Migration):
    dependencies = [("accounting", "0037_cash_entry_spends")]
    operations = [guard_migration([("accounting", "CashEntry")])]
