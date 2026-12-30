from django.core.management import call_command
from django.db import migrations


def create_cache_table(apps, schema_editor):
    # Does nothing if the table is already there.
    call_command(
        "createcachetable", database=schema_editor.connection.alias, verbosity=0
    )


class Migration(migrations.Migration):
    # Login limits are counted in the cache, so login fails without this table.

    dependencies = [("core", "0003_review_fixes")]

    operations = [migrations.RunPython(create_cache_table, migrations.RunPython.noop)]
