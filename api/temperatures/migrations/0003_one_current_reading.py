from django.db import migrations, models


class Migration(migrations.Migration):
    # Separate from 0002: Postgres can't add an index in the same transaction as the
    # row updates there.
    dependencies = [("temperatures", "0002_morning_night_and_corrections")]

    operations = [
        migrations.AddConstraint(
            model_name="temperaturereading",
            constraint=models.UniqueConstraint(
                condition=models.Q(("superseded_at__isnull", True)),
                fields=("equipment", "business_date", "period"),
                name="unique_current_reading_per_equipment_per_period",
            ),
        ),
    ]
