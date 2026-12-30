import csv

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import Location
from waste.models import WasteItem

COLUMNS = ("location", "name", "unit")


class Command(BaseCommand):
    help = "Add or update waste items from a CSV with the columns location, name, unit."

    def add_arguments(self, parser):
        parser.add_argument("csv_file")

    @transaction.atomic
    def handle(self, *args, csv_file, **options):
        try:
            # utf-8-sig: Excel puts an invisible marker at the start of its CSV files.
            with open(csv_file, newline="", encoding="utf-8-sig") as file:
                reader = csv.DictReader(file)
                missing = set(COLUMNS) - set(reader.fieldnames or ())
                if missing:
                    raise CommandError(f"Missing columns: {', '.join(sorted(missing))}")
                rows = [(reader.line_num, row) for row in reader]
        except OSError as error:
            raise CommandError(error)
        except UnicodeDecodeError:
            raise CommandError("Save the file as 'CSV UTF-8' and try again.")

        added = updated = 0
        errors = []
        for line, row in rows:
            location_name, name, unit = ((row[column] or "").strip() for column in COLUMNS)
            try:
                location = Location.objects.get(name__iexact=location_name)
            except Location.DoesNotExist:
                errors.append(f"Line {line}: no location called '{location_name}'")
                continue
            except Location.MultipleObjectsReturned:
                errors.append(f"Line {line}: more than one location called '{location_name}'")
                continue
            item = WasteItem.objects.filter(location=location, name__iexact=name).first()
            is_new = item is None
            item = item or WasteItem(location=location, name=name)
            item.unit = unit
            try:
                item.full_clean()
            except ValidationError as error:
                errors.append(f"Line {line}: {error.message_dict}")
                continue
            item.save()
            added += is_new
            updated += not is_new

        if errors:
            raise CommandError("Nothing was imported.\n" + "\n".join(errors))
        self.stdout.write(self.style.SUCCESS(f"{added} added, {updated} updated."))
