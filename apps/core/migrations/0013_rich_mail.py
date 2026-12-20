import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0012_subscription_presentation'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(model_name="internalmail", name="rich_body", field=models.TextField(blank=True)),
        migrations.AddField(model_name="internalmail", name="cc",
                            field=models.ManyToManyField(blank=True, related_name="+", to=settings.AUTH_USER_MODEL)),
        migrations.AddField(model_name="internalmail", name="bcc",
                            field=models.ManyToManyField(blank=True, related_name="+", to=settings.AUTH_USER_MODEL)),
        migrations.CreateModel(
            name='MailAttachment',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('storage_key', models.CharField(max_length=100, unique=True)),
                ('filename', models.CharField(max_length=200)),
                ('media_type', models.CharField(max_length=100)),
                ('size', models.PositiveIntegerField()),
                ('mail', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='attachments', to='core.internalmail')),
            ],
            options={
                'ordering': ['pk'],
                'default_permissions': (),
            },
        ),
    ]
