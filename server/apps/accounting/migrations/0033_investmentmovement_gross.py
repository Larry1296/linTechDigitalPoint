from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounting", "0032_investmentmovement_fund_dated")]
    operations = [migrations.AddField(model_name="investmentmovement", name="gross",
                                      field=models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True))]
