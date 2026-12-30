from django.db import migrations, models


def flag_existing_readings(apps, schema_editor):
    TemperatureReading = apps.get_model("temperatures", "TemperatureReading")
    TemperatureReading.objects.filter(
        models.Q(temperature__lt=models.F("equipment__min_temp"))
        | models.Q(temperature__gt=models.F("equipment__max_temp"))
    ).update(is_out_of_range=True)


def retire_older_duplicates(apps, schema_editor):
    """Keep only the newest reading current; the rest stay as history."""
    TemperatureReading = apps.get_model("temperatures", "TemperatureReading")
    seen = set()
    for reading in TemperatureReading.objects.order_by("-recorded_at", "-pk"):
        key = (reading.equipment_id, reading.business_date)
        if key in seen:
            reading.superseded_at = reading.recorded_at
            reading.save(update_fields=["superseded_at"])
        seen.add(key)


class Migration(migrations.Migration):
    dependencies = [("temperatures", "0001_initial")]

    operations = [
        migrations.AddField(
            model_name="temperaturereading",
            name="period",
            field=models.CharField(
                choices=[("morning", "Morning"), ("night", "Night")],
                default="night",
                max_length=16,
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="temperaturereading",
            name="is_out_of_range",
            field=models.BooleanField(default=False, editable=False),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="temperaturereading",
            name="superseded_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.RunPython(flag_existing_readings, migrations.RunPython.noop),
        migrations.RunPython(retire_older_duplicates, migrations.RunPython.noop),
    ]
