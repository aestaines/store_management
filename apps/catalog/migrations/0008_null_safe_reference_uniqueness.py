from django.db import migrations, models
from django.db.models.functions import Coalesce


class Migration(migrations.Migration):
    dependencies = [("catalog", "0007_copy_product_references")]
    operations = []
    for model, fields in (
        ("category", ("name", "code")),
        ("brand", ("name",)),
        ("unitofmeasurement", ("name", "abbreviation")),
    ):
        operations.append(migrations.AddField(
            model_name=model, name="ownership_key",
            field=models.GeneratedField(
                expression=Coalesce("business_entity", models.Value(0)),
                output_field=models.BigIntegerField(), db_persist=True,
            ),
        ))
        for field in fields:
            name = f"uniq_{model}_tenant_{field}"
            operations.extend([
                migrations.RemoveConstraint(model_name=model, name=name),
                migrations.AddConstraint(model_name=model,
                    constraint=models.UniqueConstraint(
                        fields=["ownership_key", field], name=name)),
            ])
