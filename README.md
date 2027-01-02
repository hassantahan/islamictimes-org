# Islamic Times Web App

Flask web app for prayer times, Qibla direction, crescent visibility, and the 2027 Hijrī observance calendar.

## Run locally

Use Python 3.11 or later.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

On Windows, activate the environment with `.venv\Scripts\Activate.ps1`. Open `http://localhost:5000`.

To run against an unpublished library release, install a candidate wheel for
your platform or build from the source archive before installing the website
requirements. A source installation needs a C compiler.

## Prayer Times and privacy

- Prayer Times, Calendar, and Crescent try your device location first, then your saved city if the device is unavailable. Allow location access over HTTPS or on localhost to use your current coordinates. Crescent fills in the location for **Calculate**.
- To start with a saved city, choose **Settings → Location on page load → Saved city first**. This skips the device lookup whenever a city is saved. Using your device for one visit keeps your saved city and preference intact.
- With **Remember settings** on and location permission still granted, the site can reuse a device reading rounded to two decimal places for up to seven days across tabs and visits. After five minutes, a return visit shows the last known location with its timestamp while checking for a new reading in the background. A successful reading starts a new seven-day period. Opening a page alone never extends it.
- **Use device location** always requests a fresh reading. The site skips reuse if rounding would change the calendar cell. It discards expired readings when the timer runs or on the next visit if the browser was closed.
- If neither location is available, Prayer Times and Calendar label Toronto as an example. Choose a city, enter coordinates, or retry **Use device location**.
- Jaʿfarī (Leva Institute) is the default prayer calculation method. Choose Custom angles to override the Fajr, Maghrib, or ʿIshāʾ angles. Blank fields use the Jaʿfarī angle.
- The daily timetable updates when its date, location, or calculation settings change. The date picker pairs each Gregorian date with its calculated civil Hijri date. The Hijri date can differ from local crescent-sighting announcements.
- The Jaʿfarī and Tehran presets show the preferred windows for ʿAṣr and ʿIshāʾ as their main entries when available. The timeline shows prayer periods and preferred windows. Open a range for timing details or visit **Methodology** for calculation rules and sources.
- **Remember settings** is on by default. This browser remembers appearance, clock format, timeline visibility, location priority, selected city, prayer settings, and calendar options across visits. Precise device coordinates and manually entered coordinates are excluded from saved settings. Turning saving off or clearing saved settings removes the settings and recent location, retaining only the opt-out.
- The site uses the selected coordinates for calculations. The daily map uses coordinates rounded to two decimal places. OpenStreetMap receives tile requests and the site's origin.
- City search runs in the browser using a bundled [GeoNames index](static/data/CITIES-LICENSE.md).

## Islamic Calendar 2027

**Calendar** offers Gregorian and Hijrī views, using precomputed visibility for one-degree
location cells and the chosen scholar. **Subscribe (.ics)** gives a URL for that
selection. Each Hijrī month starts with a separate all-day entry, even when
another observance falls on the same day. Subscriptions update when the calendar app refreshes.
A downloaded copy is a snapshot.

Record applicable announcements in `webapp/data/observances/confirmations.json`. Each
entry declares the first daytime date, source, UTC announcement time, scholar, and
the cell IDs covered. The last number in a subscription URL is its location cell.
Keep earlier entries and use a unique increasing revision for each new announcement.
A later revision for the same scholar, Hijrī month, and cell takes precedence.
For example, this is the shape of a fictional record:

```json
{
  "scholar": "sistani",
  "year": 1449,
  "month": 2,
  "start": "2027-07-05",
  "source": "https://example.org/simulated-announcement",
  "revision": 1,
  "announcedAt": "2027-07-04T23:30:00Z",
  "cells": [47980]
}
```

Merge the updated list to deploy verified announcements. The website and feed both
read that list and recalculate subsequent projected dates from the confirmed start.
The feed keeps the subscription URL and event IDs when Gregorian dates move.

`scripts/pack_observance_windows.py` packages the preview's precomputed visibility
windows for the website. The event catalogue and geographic confirmation scope are
kept in the website repository.

## Application structure

- `app.py` starts Flask. `webapp/routes/` defines the endpoints and `webapp/services/` connects them to the calculations and maps.
- `templates/` holds the server-rendered pages. `static/` holds the shared styles and page scripts.

### API endpoints

- `GET /healthz`
- `POST /prayer_times`
- `GET /hijri_month/<year>/<month>`
- `GET /upcoming_hijri?date=YYYY-MM-DD`
- `POST /vis_calc`
- `GET /maps_index`

`POST /generate_map` is retired because the site uses precomputed maps.
The daily prayer schedule export remains an internal feature.

### Tests

```bash
python -m unittest discover -s tests -p 'test_*.py'
```

The optional browser tests simulate location and permissions in Chromium and route
requests directly to the Flask test client.

```bash
python -m pip install playwright
python -m playwright install chromium
python -m unittest discover -s tests -p 'browser_*.py'
```

### Deployment

The Render deployment builds from `main` using `render.yaml` and `Dockerfile`
and installs the library from PyPI.
Verify that the required `islamic_times` release is available on PyPI before
merging a library dependency update into the deployment branch.

- `MAPS_BASE` defaults to `https://islamictimes-maps.onrender.com`
- `MAPS_INDEX_CACHE_TTL` defaults to 3600 seconds
- `ENABLE_DEBUG_ROUTES=1` enables `GET /__debug/gunicorn_args`
