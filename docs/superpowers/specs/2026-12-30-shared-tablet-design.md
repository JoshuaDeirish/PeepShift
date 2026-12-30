# Shared tablet and sign-in

**Why:** Staff use their own phones and a shared kitchen tablet. If one person stays
signed in on the tablet, everyone after them signs things off under the wrong name.

## Rules
- **Phone:** sign in once with phone number and PIN, then stay signed in.
- **Tablet:** a manager sets it up once, which ties it to one location. After that it
  shows a list of names; a person taps theirs and enters their PIN.
- The signed-in person's name stays large at the top of the tablet. "Done" signs them
  out, and so does 120 seconds without a touch, with a warning for the last 15.
- Leaving the tablet does not sign the person out of their phone: the tablet forgets the
  login, it does not call log out. It never saves a person's login, so a refresh signs
  them out too.
- The names list holds active people at that location, and never phone numbers.
- 5 tries a minute per person, counted together for phone and tablet.
- A manager can turn a tablet off. Its key stops working and the last person who used it
  is signed out everywhere.

## API
- `POST /api/tablets/` (manager+): `name`, and `location` when they have several. Returns
  `key` once; only its hash is stored.
- `GET /api/tablets/` (manager+): tablets that are on, at their locations.
- `POST /api/tablets/<id>/turn-off/` (manager+)
- `GET /api/tablets/people/`: needs the `X-Tablet-Key` header.
- `POST /api/auth/login/`: `phone` + `pin`, or `user` + `pin` with `X-Tablet-Key`.
- A key that is wrong or turned off gets a 403, so the tablet knows to ask for setup.

## Approaches
- **Names list, PIN and timeout (picked by Joshua):** staff already use a system like it.
- **Phone number and PIN each time:** no API change, but slow to type.
- **PIN on every check:** strongest proof, but too slow for a long list.

## Known limit
Someone who walks away without "Done" can be impersonated for up to 120 seconds.
