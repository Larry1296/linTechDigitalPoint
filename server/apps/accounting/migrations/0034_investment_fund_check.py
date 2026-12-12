from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounting", "0033_investmentmovement_gross")]
    operations = [
        migrations.AddField(model_name="investment", name="fund_balance", field=models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)),
        migrations.AddField(model_name="investment", name="fund_checked_at", field=models.DateTimeField(null=True, blank=True)),
    ]
