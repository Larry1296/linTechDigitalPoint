from django.db import migrations, models


def mark(apps, schema_editor):
    """Records already dated from a fund's statement: the October 2026 CIC import and the November statement sync."""
    Movement = apps.get_model("accounting", "InvestmentMovement")
    AuditLog = apps.get_model("core", "AuditLog")
    Movement.objects.filter(models.Q(idempotency_key__startswith="cic-stmt-") | models.Q(idempotency_key__startswith="fund-stmt-")).update(fund_dated=True)
    synced = AuditLog.objects.filter(object_type="InvestmentMovement", after__reason__icontains="as on the fund's statement").values_list("object_id", flat=True)
    Movement.objects.filter(pk__in=[int(pk) for pk in synced if str(pk).isdigit()]).update(fund_dated=True)
    # Instant-withdrawal charges take their withdrawal's date.
    Movement.objects.filter(charge_of__fund_dated=True).update(fund_dated=True)


class Migration(migrations.Migration):
    dependencies = [("accounting", "0031_investment_holder_and_profit_taken"), ("core", "0001_initial")]
    operations = [
        migrations.AddField(model_name="investmentmovement", name="fund_dated", field=models.BooleanField(default=False)),
        migrations.RunPython(mark, migrations.RunPython.noop),
    ]
