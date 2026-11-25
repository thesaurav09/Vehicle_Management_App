# Transport Log - Flet Proof of Concept

## What this is
A Python/Flet rebuild of the Trip Log screens currently built in AppSheet,
matching the 4 reference screenshots (splash, home list + tabs, drawer,
and the Self Service Log form).

## Folder structure
```
transport_log_flet/
├── main.py              # Entry point - wires all screens together
├── theme.py              # Shared colors/spacing
├── api_client.py         # Mock backend calls (swap for real Cloud
│                          # Function requests later - see comments inside)
├── requirements.txt
├── assets/
│   └── kamakhya_logo.png # <-- put your actual logo file here
└── screens/
    ├── splash_screen.py
    ├── home_screen.py
    ├── drawer.py
    └── form_screen.py
```

## Before running
1. `pip install -r requirements.txt`
2. Drop your actual Kamakhya Biofuels logo PNG into `assets/kamakhya_logo.png`
   (the code references this exact filename).

## Run it
```
flet run main.py
```
This opens the app in a desktop window for fast iteration. To preview on
your phone instead, install the free "Flet" app from your app store and
scan the QR code `flet run` prints, which live-reloads onto your device
as you edit the code.

## What's real vs. mocked right now
- All 4 screens are fully built and navigable.
- `api_client.py` returns fake data instantly (no real backend yet) -
  this lets you test and refine the UI without waiting on Phase 3
  (the Python Cloud Function API) to be finished first.
- Google Sign-In is hardcoded to one email for now (see `SIGNED_IN_EMAIL`
  in `main.py`) - real OAuth wiring is Phase 2 of the overall plan.
- Only the Trip Log tab (via the Self Service Log form) is wired to real
  interaction. Fuel/Maintenance/Incident tabs are visible and tappable
  in the bottom nav bar but not yet built out - repeat the same pattern
  as this file set once this one is confirmed working end-to-end.

## Next steps (matches the phased plan)
1. Build the real Apps Script... actually, Python Cloud Function API
   (Phase 3), then point the functions inside api_client.py at it.
2. Wire real Google Sign-In (Phase 2).
3. Add the offline queue (Phase 6) so entries made without signal sync
   automatically later.
4. Repeat home_screen.py + form_screen.py's pattern for Fuel,
   Maintenance, and Incident.
