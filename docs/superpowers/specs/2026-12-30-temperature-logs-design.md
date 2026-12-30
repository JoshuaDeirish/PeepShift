# Temperature logs

**Why:** Replaces the paper fridge/freezer sheet. Each reading is tied to the person who
took it, with the server's time.

## Rules
- Two logs a day, morning and night. The person picks which; the server sets who, when
  and the business date.
- One current reading per fridge, per log, per day. A second person gets a 409.
- An out-of-range reading always saves. The response carries a message for the pop-up:
  move the product and tell a manager. A note is optional and can be added afterwards.
- A mistake is corrected with a new reading; the old one stays. The person who took it, or
  a supervisor and above, can correct it, on the same business date only.
- Limits are per fridge, changed by a manager or admin. Each reading stores whether it was
  out of range when taken, so changing a limit never rewrites history.

## Approaches
- **Message plus optional note (picked by Joshua):** nobody is tempted to fake a good
  number to skip a form.
- **Required note:** stronger record, but encourages faking.

## Not in this change
- Notifying managers automatically. The pop-up itself (frontend).
