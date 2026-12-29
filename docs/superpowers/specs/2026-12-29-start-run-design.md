# Start a closing run, and repair the API foundation

**Why:** Per-person, server-timestamped sign-offs are the point of PEEP. Nothing can
be signed off until the API is reachable and a night's run exists.

## Goals
- Route the accounts and checklists APIs under `/api/`.
- Fix the `ZoneInfo` import, the user-create PIN response, and `requirements.txt`.
- `POST /api/runs/start/` takes `station_id` only. Location and business date come
  from the server. It returns tonight's run, creating it if needed (201 new, 200 existing).
- Tests for start, the six known security gaps, and reset-PIN/deactivate access (location scope; only admins manage managers and admins).

## Rules
- A station has one checklist per night: closing. (Decided by Joshua.)
- One run per station per business date, enforced by the database. A version published
  mid-shift does not create a second run or change the existing one.
- A new run uses the latest published version of an active template that has items for
  the station. If there is none, 400.
- A station at someone else's location, or an inactive one, is a 404.
- The run shows only its own station's items.

## Approaches
- **Station only (picked):** smallest request, and the uniqueness rule can live in the database.
- **Station and template:** needed only if a station had several checklists a night. It doesn't.

## Not in this change
- Complete/uncomplete: next, designed separately. Unchecking keeps full history.
- Sign-off, temperatures, waste, frontend.
