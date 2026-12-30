# Waste sheet

**Why:** Replaces the paper waste sheet. Waste is written down as it happens, tied to the
person who logged it, with the server's time.

## Rules
- A person picks an item and enters how much. A note is optional. The server sets who,
  when and the business date.
- The same item can be logged any number of times a night, by anyone.
- Everyone at the location sees tonight's entries.
- A wrong amount is corrected with a new entry; an accidental entry is removed. Both keep
  the old row, with who changed it and when. A wrong item is removed and logged again.
- The person who logged it, or a supervisor and above, can correct or remove it, on the
  same business date only.
- Each entry stores the unit it was logged in, so editing an item never rewrites history.
- Items are managed in Django admin or imported from a CSV: `location,name,unit`.

## Approaches
- **Log as it happens (picked by Joshua):** one entry per event, each with its own person
  and time.
- **One total per item at close:** fewer entries, but one person fills in the whole sheet.

## Not in this change
- Cost. The columns exist but stay empty: the numbers are too hard to get.
- Reason. Saved as "other" and not shown.
