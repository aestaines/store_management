from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("stores", "0015_warehouse_code_per_store"),
        ("accounts", "0029_otpchallenge_purpose"),
    ]

    operations = [
        migrations.CreateModel(
            name="OwnerOperatingBranch",
            fields=[
                ("business", models.OneToOneField(on_delete=models.CASCADE, primary_key=True,
                                                  serialize=False, to="stores.businessentity")),
                ("assignment", models.ForeignKey(on_delete=models.CASCADE, to="accounts.userstoreassignment")),
            ],
        ),
    ]
