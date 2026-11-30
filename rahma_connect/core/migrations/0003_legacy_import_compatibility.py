import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0002_don_photo"),
    ]

    operations = [
        migrations.AlterField(
            model_name="besoin",
            name="association",
            field=models.ForeignKey(
                limit_choices_to={"role": "association"},
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="besoins",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AlterField(
            model_name="stock",
            name="association",
            field=models.ForeignKey(
                limit_choices_to={"role": "association"},
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="stocks",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AlterField(
            model_name="mission",
            name="association",
            field=models.ForeignKey(
                limit_choices_to={"role": "association"},
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="missions_recues",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="don",
            name="distance_km",
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=7, null=True),
        ),
        migrations.AddField(
            model_name="mission",
            name="type_livreur",
            field=models.CharField(blank=True, max_length=50),
        ),
    ]
