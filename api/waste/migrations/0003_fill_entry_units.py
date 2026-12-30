from django.db import migrations
from django.db.models import OuterRef, Subquery


def copy_units(apps, schema_editor):
    WasteItem = apps.get_model("waste", "WasteItem")
    apps.get_model("waste", "WasteEntry").objects.update(
        unit=Subquery(WasteItem.objects.filter(pk=OuterRef("item_id")).values("unit"))
    )


class Migration(migrations.Migration):
    # Separate from 0002: Postgres can't alter a table it has just updated rows in.

    dependencies = [("waste", "0002_entry_history_and_unit")]

    operations = [migrations.RunPython(copy_units, migrations.RunPython.noop)]
