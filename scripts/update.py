#!/usr/bin/env python3
"""Fetch open jobs, classify them, and write data/jobs.json and data/history.json.

Standard library only, so the GitHub Action needs no install step.

Flow:  search feeds -> normalise -> filter and classify by title -> locate
       -> read the full ad for jobs not seen before -> extract skills -> write.

If every source fails, or the result is suspiciously small, the script exits
with an error and leaves the previous data in place.
"""
import base64
import csv
import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
BA = os.environ.get("BA_API", "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc")
ARBEITNOW = os.environ.get("ARBEITNOW_API", "https://www.arbeitnow.com/api/job-board-api")
PAUSE = float(os.environ.get("PAUSE", "0.25"))
# Public client id used by arbeitsagentur.de itself. It is not a secret.
BA_HEADERS = {"X-API-Key": "jobboerse-jobsuche"}

STATES = {
    "BADEN_WUERTTEMBERG": "Baden-Württemberg", "BAYERN": "Bayern", "BERLIN": "Berlin",
    "BRANDENBURG": "Brandenburg", "BREMEN": "Bremen", "HAMBURG": "Hamburg", "HESSEN": "Hessen",
    "MECKLENBURG_VORPOMMERN": "Mecklenburg-Vorpommern", "NIEDERSACHSEN": "Niedersachsen",
    "NORDRHEIN_WESTFALEN": "Nordrhein-Westfalen", "RHEINLAND_PFALZ": "Rheinland-Pfalz",
    "SAARLAND": "Saarland", "SACHSEN": "Sachsen", "SACHSEN_ANHALT": "Sachsen-Anhalt",
    "SCHLESWIG_HOLSTEIN": "Schleswig-Holstein", "THUERINGEN": "Thüringen",
}


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def get_json(url, headers=None, tries=3):
    req = urllib.request.Request(
        url, headers={"Accept": "application/json", "User-Agent": "ai-jobs-map/1.0", **(headers or {})})
    for n in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404, 410) or n == tries - 1:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError):
            if n == tries - 1:
                raise
        time.sleep(2 ** (n + 1))


# ---------- pure helpers (covered by tests) ----------

def compile_config(cfg):
    rx = lambda p: re.compile(p, re.I)
    return {
        "tracks": [(t["id"], rx(t["title"])) for t in cfg["tracks"]],
        "must": rx(cfg["title_must_match"]),
        "exclude": rx(cfg["title_exclude"]),
        "skills": [(s["name"], rx(s["re"])) for s in cfg["skills"]],
    }


def classify(title, rules):
    """Return the first matching track id, or None if the job does not belong here."""
    if not rules["must"].search(title) or rules["exclude"].search(title):
        return None
    return next((tid for tid, rx in rules["tracks"] if rx.search(title)), None)


def find_skills(text, rules):
    return [name for name, rx in rules["skills"] if rx.search(text)]


def strip_html(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def language(text):
    """'en' or 'de' for a full ad, judged by common function words."""
    words = re.findall(r"[a-zäöüß]+", text.lower())
    if len(words) < 40:
        return None
    en = sum(w in {"the", "and", "of", "to", "you", "with", "our", "for", "we", "is"} for w in words)
    de = sum(w in {"und", "der", "die", "das", "mit", "wir", "für", "du", "sie", "von", "ist"} for w in words)
    return "en" if en > de else "de"


def german_level(text):
    """CEFR level that an ad asks for in German, if it states one."""
    near = (re.search(r"(?:deutsch|german)[^.;•\n]{0,45}?\b([ABC][12])\b", text, re.I)
            or re.search(r"\b([ABC][12])\b[^.;•\n]{0,25}?(?:deutsch|german)", text, re.I))
    return near.group(1).upper() if near else None


def clean_title(t):
    t = re.sub(r"\s*[\(\[]\s*(?:[mwfdxi]|all genders?|gn|div\.?)(?:\s*[/|,*]\s*[mwfdxi*]+)*\s*[\)\]]", "", strip_html(t), flags=re.I)
    t = re.sub(r"^#\d+\s+", "", t)
    t = re.sub(r"\s+[-–]?\s*\b[mwfd]\s*/\s*[mwfd]\s*/\s*[mwfdx]\b", "", t)
    return re.sub(r"\s{2,}", " ", t).strip(" -–|*") or t


def salary(job):
    if job.get("verguetungsangabe") != "JAHRESGEHALT":
        return None
    lo, hi = job.get("gehaltsspanneVon"), job.get("gehaltsspanneBis")
    if not lo:
        lo = hi = job.get("festgehalt")
    try:
        lo, hi = round(float(lo)), round(float(hi or lo))
    except (TypeError, ValueError):
        return None
    return [lo, hi] if 20000 <= lo <= hi <= 400000 else None


def safe_url(u):
    return u if isinstance(u, str) and re.match(r"https?://[^\s\"'<>]+$", u) else None


def dedupe(jobs):
    """Drop repeats of the same ad: same title, employer and town. Keep the newest."""
    best = {}
    for j in jobs:
        key = tuple(re.sub(r"\W+", "", str(j[k]).lower()) for k in ("title", "company", "city"))
        if key not in best or j["date"] > best[key]["date"]:
            best[key] = j
    return list(best.values())


# ---------- places ----------

class Places:
    def __init__(self):
        with open(ROOT / "scripts" / "plz.csv", encoding="utf-8") as f:
            self.plz = {r[0]: (float(r[1]), float(r[2])) for r in list(csv.reader(f))[1:]}
        cities = json.loads((ROOT / "scripts" / "cities.json").read_text("utf-8"))
        self.city = {k.lower(): (self.plz[p], state) for k, (p, state, _) in cities.items()}
        self.german = {k.lower(): name for k, (_, _, name) in cities.items()}

    def locate(self, plz=None, city=None):
        if plz and str(plz).zfill(5) in self.plz:
            return self.plz[str(plz).zfill(5)]
        hit = self.city.get((city or "").lower())
        return hit[0] if hit else None

    def from_text(self, text):
        """Match free text such as 'Munich, Germany' against the known cities."""
        for part in re.split(r"[,/|()]| - ", text or ""):
            hit = self.city.get(part.strip().lower())
            if hit:
                return self.german[part.strip().lower()], hit[0], hit[1]
        return None


# ---------- sources ----------

def from_ba(raw, places):
    title = raw.get("stellenangebotsTitel") or raw.get("hauptberuf") or ""
    ref = raw.get("referenznummer")
    for loc in raw.get("stellenlokationen") or []:
        adr = loc.get("adresse") or {}
        land = str(adr.get("land") or "DEUTSCHLAND").upper()
        if land not in ("DEUTSCHLAND", "DE"):
            continue
        city = re.split(r",", adr.get("ort") or "")[0].strip()
        lat, lon = loc.get("breite"), loc.get("laenge")
        if not lat or not lon:
            pos = places.locate(adr.get("plz"), city)
            if not pos:
                continue
            lat, lon = pos
        if not ref or not city:
            continue
        region = str(adr.get("region") or "")
        return {
            "id": ref, "src": "ba", "title": clean_title(title), "company": strip_html(raw.get("firma")) or "Not named",
            "city": city, "state": STATES.get(region, region.replace("_", " ").title()),
            "lat": round(float(lat), 3), "lon": round(float(lon), 3),
            "date": str(raw.get("datumErsteVeroeffentlichung") or raw.get("aenderungsdatum") or "")[:10],
            "remote": bool(raw.get("homeofficemoeglich")), "pay": salary(raw),
            "url": "https://www.arbeitsagentur.de/jobsuche/jobdetail/" + urllib.parse.quote(ref),
        }
    return None


def fetch_ba(cfg, places, rules):
    jobs, failed = {}, 0
    for term in cfg["searches"]:
        try:
            for page in range(1, cfg["pages_per_search"] + 1):
                q = urllib.parse.urlencode({"was": term, "angebotsart": 1, "size": 100, "page": page})
                rows = (get_json(f"{BA}/v6/jobs?{q}", BA_HEADERS) or {}).get("ergebnisliste") or []
                for raw in rows:
                    if raw.get("referenznummer") in jobs:
                        continue
                    if not classify(raw.get("stellenangebotsTitel") or "", rules):
                        continue
                    j = from_ba(raw, places)
                    if j:
                        jobs[j["id"]] = j
                time.sleep(PAUSE)
                if len(rows) < 100:
                    break
        except Exception as e:  # one bad search must not lose the others
            failed += 1
            log(f"  search '{term}' failed: {e}")
    log(f"Arbeitsagentur: {len(jobs)} jobs, {failed}/{len(cfg['searches'])} searches failed")
    if failed * 2 > len(cfg["searches"]):
        raise RuntimeError("more than half of the Arbeitsagentur searches failed")
    return list(jobs.values())


def ba_details(ref):
    enc = urllib.parse.quote(base64.b64encode(ref.encode()).decode(), safe="")
    d = get_json(f"{BA}/v4/jobdetails/{enc}", BA_HEADERS, tries=2) or {}
    return strip_html(d.get("stellenangebotsBeschreibung") or d.get("stellenbeschreibung") or "")


def fetch_arbeitnow(cfg, places, rules):
    jobs = []
    for page in range(1, 6):
        rows = (get_json(f"{ARBEITNOW}?page={page}") or {}).get("data") or []
        for raw in rows:
            title = raw.get("title") or ""
            place = places.from_text(raw.get("location"))
            url = safe_url(raw.get("url"))
            if not (place and url and classify(title, rules)):
                continue
            text = strip_html(raw.get("description"))
            city, (lat, lon), state = place
            jobs.append({
                "id": "an-" + str(raw.get("slug")), "src": "an", "title": clean_title(title),
                "company": strip_html(raw.get("company_name")) or "Not named",
                "city": city, "state": state, "lat": round(lat, 3), "lon": round(lon, 3),
                "date": dt.datetime.fromtimestamp(int(raw.get("created_at") or 0), dt.timezone.utc).strftime("%Y-%m-%d"),
                "remote": bool(raw.get("remote")), "pay": None, "url": url, "_text": text,
            })
        if not rows:
            break
        time.sleep(PAUSE)
    log(f"Arbeitnow: {len(jobs)} jobs")
    return jobs


# ---------- build ----------

def enrich(job, text, rules):
    full = bool(text)
    job["skills"] = find_skills(f"{job['title']} {text}", rules)
    job["read"] = full
    job["lang"] = language(text) if full else None
    job["german"] = german_level(text) if full else None


def read_old():
    try:
        return json.loads((DATA / "jobs.json").read_text("utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {"jobs": []}


def read_history():
    """Past daily totals. A missing or damaged file starts a new history."""
    try:
        hist = json.loads((DATA / "history.json").read_text("utf-8"))
        return [h for h in hist if isinstance(h, dict) and "date" in h] if isinstance(hist, list) else []
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as e:
        log(f"history.json is unreadable, starting a new one: {e}")
        return []


def write(jobs, cfg, today, stamp):
    keep = ("id", "src", "track", "title", "company", "city", "state", "lat", "lon", "date",
            "remote", "pay", "url", "skills", "read", "lang", "german")
    rows = [{k: j.get(k) for k in keep if j.get(k) not in (None, False, "")} for j in jobs]
    rows.sort(key=lambda j: (j.get("date", ""), j["id"]), reverse=True)
    out = {
        "updated": stamp, "new_days": cfg["new_days"],
        "tracks": [{"id": t["id"], "name": t["name"]} for t in cfg["tracks"]],
        "skills": [{"name": s["name"], "mine": bool(s.get("mine"))} for s in cfg["skills"]],
        "jobs": rows,
    }
    hist = read_history()
    DATA.mkdir(exist_ok=True)
    body = json.dumps(out, ensure_ascii=False, separators=(",", ":")).replace(',{"id":', ',\n{"id":')
    (DATA / "jobs.json").write_text(body + "\n", "utf-8")

    counts = {t["id"]: sum(j["track"] == t["id"] for j in jobs) for t in cfg["tracks"]}
    hist = [h for h in hist if h["date"] != today] + [{"date": today, "total": len(jobs), **counts}]
    (DATA / "history.json").write_text(json.dumps(hist[-400:], separators=(",", ":")).replace("},", "},\n") + "\n", "utf-8")
    return counts


def main():
    cfg = json.loads((ROOT / "config.json").read_text("utf-8"))
    rules = compile_config(cfg)
    try:
        places = Places()
    except (OSError, ValueError, LookupError) as e:
        sys.exit(f"Cannot read scripts/plz.csv or scripts/cities.json: {e}. Previous data left untouched.")
    now = dt.datetime.now(dt.timezone.utc)
    today = now.strftime("%Y-%m-%d")
    cutoff = (now - dt.timedelta(days=cfg["max_age_days"])).strftime("%Y-%m-%d")
    old = read_old()
    known = {j["id"]: j for j in old["jobs"]}

    jobs = []
    for name, fetch in (("Arbeitsagentur", fetch_ba), ("Arbeitnow", fetch_arbeitnow)):
        try:
            jobs += fetch(cfg, places, rules)
        except Exception as e:
            log(f"{name} failed: {e}")
            prefix = "ba" if name == "Arbeitsagentur" else "an"
            kept = [dict(j) for j in old["jobs"] if j.get("src") == prefix]
            log(f"  keeping {len(kept)} jobs from the last run")
            jobs += kept
            if prefix == "ba":
                sys.exit("Main source unavailable. Previous data left untouched.")

    jobs = [j for j in dedupe(jobs) if cutoff <= j["date"] <= today]
    if len(jobs) < 20 or len(jobs) < 0.3 * len(old["jobs"]):
        sys.exit(f"Only {len(jobs)} jobs found (was {len(old['jobs'])}). Previous data left untouched.")

    budget = cfg["max_details_per_run"]
    jobs.sort(key=lambda j: j["date"], reverse=True)
    for j in jobs:
        j["track"] = classify(j["title"], rules) or "backend"
        prev = known.get(j["id"])
        if "_text" in j:
            enrich(j, j.pop("_text"), rules)
        elif prev and prev.get("read"):
            for k in ("skills", "read", "lang", "german"):
                j[k] = prev.get(k)
        elif budget > 0:
            budget -= 1
            try:
                enrich(j, ba_details(j["id"]), rules)
            except Exception as e:
                log(f"  details {j['id']}: {e}")
                enrich(j, "", rules)
            time.sleep(PAUSE)
        else:
            enrich(j, "", rules)

    counts = write(jobs, cfg, today, now.strftime("%Y-%m-%dT%H:%MZ"))
    fresh = sum(j["id"] not in known for j in jobs)
    log(f"Wrote {len(jobs)} jobs ({fresh} not seen before), {counts}")


if __name__ == "__main__":
    main()
