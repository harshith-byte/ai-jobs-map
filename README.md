# AI jobs map

A 3D map of open AI, platform and backend jobs in Germany. One block is one job. It refreshes itself every morning.

**Site:** https://harshith-byte.github.io/ai-jobs-map/

## How it updates

`.github/workflows/update.yml` runs every day at 04:17 UTC:

1. `scripts/update.py` searches the two job sources for the terms in `config.json`.
2. It keeps jobs whose title fits a track, removes repeats, and drops ads older than 60 days.
3. It reads the full ad for jobs it has not seen before and tags skills, ad language and German level.
4. The new data is committed to `data/` and the site is published to GitHub Pages.

If the main source is down, the site keeps the last good data and the run is marked as failed, so GitHub emails you.

A push to `main` skips steps 1 to 3 and publishes the saved data within a minute or two.

To update right away: **Actions → Update jobs and publish → Run workflow**.

## Change what it shows

Everything is in `config.json`:

| Setting | What it does |
| --- | --- |
| `searches` | Terms sent to the federal job search |
| `tracks` | Title patterns for each block colour. The first match wins |
| `title_must_match`, `title_exclude` | Which titles to keep or drop |
| `skills` | Skill names and patterns. `"mine": true` marks the highlighted stack and lifts matching jobs in the list |
| `max_age_days`, `new_days` | When an ad expires, and how long it counts as new |

Colours are in `style.css` and at the top of `app.js`.

## Run it on your computer

Needs Python 3.10 or newer, with no packages to install.

```
python scripts/update.py
python -m unittest discover -s tests
python -m http.server 8000
```

Then open http://localhost:8000.

## Sources

- Jobs: [Bundesagentur für Arbeit](https://www.arbeitsagentur.de/jobsuche/) (the interface behind its public job search, which has no official documentation and can change) and the [Arbeitnow](https://www.arbeitnow.com/) job board API
- State outlines: [deutschlandGeoJSON](https://github.com/isellsoap/deutschlandGeoJSON)
- Postcode coordinates: [plz_geocoord](https://github.com/WZBSocialScienceCenter/plz_geocoord), Apache License 2.0, rounded
- [three.js](https://threejs.org/) (MIT) and [Archivo](https://github.com/Omnibus-Type/Archivo) (OFL), both in `lib/`
