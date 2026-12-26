from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0025_subscription_closure")]
    operations = [
        migrations.AddField(
            model_name="billingstatement", name="upgrade",
            field=models.OneToOneField(blank=True, null=True, on_delete=models.PROTECT,
                                       related_name="adjustment", to="core.planchangerequest"),
        ),
        migrations.AddField(
            model_name="billingstatement", name="calculation",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
