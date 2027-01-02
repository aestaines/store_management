from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("sales", "0032_package_repacking"),
        ("treasury", "0003_remove_expenserequest_treasury_expense_independent_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="cashdeposit",
            name="bank_account",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                                    related_name="pos_deposits", to="treasury.fundaccount"),
        ),
    ]
