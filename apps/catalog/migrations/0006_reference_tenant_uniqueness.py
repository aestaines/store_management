from django.db import migrations, models
import django.core.validators


class Migration(migrations.Migration):
    dependencies = [("catalog", "0005_reference_tenant_ownership")]

    operations = [
        migrations.AlterField("category", "name", models.CharField(max_length=120)),
        migrations.AlterField("category", "code", models.CharField(
            "Code", max_length=6,
            validators=[django.core.validators.RegexValidator(
                r"^[A-Z0-9]{2,6}$", "Use 2 to 6 capital letters or digits."
            )],
            help_text="Short code used in generated SKUs, e.g. RICE.",
        )),
        migrations.AlterField("brand", "name", models.CharField(max_length=120)),
        migrations.AlterField("unitofmeasurement", "name", models.CharField(max_length=50)),
        migrations.AlterField("unitofmeasurement", "abbreviation", models.CharField(max_length=10)),
    ] + [
        migrations.AddConstraint(
            model_name=model,
            constraint=models.UniqueConstraint(
                fields=["business_entity", field],
                name=f"uniq_{model}_tenant_{field}",
            ),
        )
        for model, fields in (
            ("category", ("name", "code")),
            ("brand", ("name",)),
            ("unitofmeasurement", ("name", "abbreviation")),
        )
        for field in fields
    ]
