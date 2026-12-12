"""Database guard on the fund check table: a check can never point at another business's records."""
from django.db import migrations
from apps.tenancy.guards import guard_migration


class Migration(migrations.Migration):
    dependencies = [("accounting", "0035_fund_checks")]
    operations = [guard_migration([("accounting", "FundCheck")])]
