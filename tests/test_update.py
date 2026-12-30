import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import update as u  # noqa: E402

RULES = u.compile_config(json.loads((ROOT / "config.json").read_text("utf-8")))


class Classify(unittest.TestCase):
    def test_tracks(self):
        for title, want in {
            "AI Engineer (m/w/d)": "ai",
            "KI-Entwickler (w/m/d)": "ai",
            "AI Platform Engineer (m/w/d) Azure & GenAI": "ai",
            "MLOps Engineer": "ai",
            "Senior DevOps Engineer (m/w/d)": "platform",
            "Cloud Engineer Kubernetes": "platform",
            "DevSecOps Platform Engineer (w/m/d)": "platform",
            "Python Backend Developer": "backend",
            "Java-Entwickler:in": "backend",
            "SPS-Programmierer (m/w/d)": None,
            "Werkstudent KI Entwicklung": None,
            "PHP Backend Entwickler (m/w/d)": None,
            "Sales Manager AI": None,
            "Maintenance Engineer": None,
        }.items():
            self.assertEqual(u.classify(title, RULES), want, title)


class Text(unittest.TestCase):
    def test_skills(self):
        got = u.find_skills("Python, FastAPI and Java on AWS. JavaScript. We go fast. RAG with FAISS.", RULES)
        self.assertEqual(got, ["Python", "Java", "FastAPI", "AWS", "Vector search", "RAG"])

    def test_german_level(self):
        self.assertEqual(u.german_level("Deutschkenntnisse auf mindestens C1-Niveau"), "C1")
        self.assertEqual(u.german_level("B2 level in German"), "B2")
        self.assertIsNone(u.german_level("Fluent English. German is a plus."))

    def test_language(self):
        self.assertEqual(u.language("You work with the team and our data to build the product. " * 6), "en")
        self.assertEqual(u.language("Wir suchen dich für die Entwicklung und den Betrieb der Plattform mit Python. " * 6), "de")
        self.assertIsNone(u.language("too short"))

    def test_title_and_url(self):
        self.assertEqual(u.clean_title("AI Engineer (m/w/d)"), "AI Engineer")
        self.assertEqual(u.clean_title("DevOps (Azure) Engineer (all genders)"), "DevOps (Azure) Engineer")
        self.assertIsNone(u.safe_url("javascript:alert(1)"))

    def test_salary(self):
        self.assertEqual(u.salary({"verguetungsangabe": "JAHRESGEHALT", "gehaltsspanneVon": 60000, "gehaltsspanneBis": 80000}), [60000, 80000])
        self.assertIsNone(u.salary({"verguetungsangabe": "STUNDENLOHN", "gehaltsspanneVon": 30}))


class Records(unittest.TestCase):
    raw = {
        "referenznummer": "10001-1-S", "stellenangebotsTitel": "AI Engineer (m/w/d)", "firma": "Example GmbH",
        "datumErsteVeroeffentlichung": "2026-12-01", "homeofficemoeglich": True,
        "stellenlokationen": [{"adresse": {"ort": "Köln, Rhein", "plz": "50667", "region": "NORDRHEIN_WESTFALEN", "land": "DEUTSCHLAND"},
                               "breite": 50.94, "laenge": 6.96}],
    }

    def test_ba_record(self):
        j = u.from_ba(self.raw, u.Places())
        self.assertEqual((j["city"], j["state"], j["lat"], j["remote"]), ("Köln", "Nordrhein-Westfalen", 50.94, True))

    def test_postcode_fallback_and_foreign(self):
        loc = {"adresse": {**self.raw["stellenlokationen"][0]["adresse"]}}
        self.assertAlmostEqual(u.from_ba({**self.raw, "stellenlokationen": [loc]}, u.Places())["lat"], 50.94, 1)
        loc["adresse"]["land"] = "OESTERREICH"
        self.assertIsNone(u.from_ba({**self.raw, "stellenlokationen": [loc]}, u.Places()))

    def test_dedupe_keeps_newest(self):
        a = {"title": "AI Engineer", "company": "X", "city": "Bonn", "date": "2026-12-01"}
        self.assertEqual(u.dedupe([a, {**a, "date": "2026-12-05"}])[0]["date"], "2026-12-05")

    def test_damaged_history_starts_over(self):
        old = u.DATA
        with tempfile.TemporaryDirectory() as d:
            u.DATA = Path(d)
            try:
                self.assertEqual(u.read_history(), [])
                (u.DATA / "history.json").write_text("{broken")
                self.assertEqual(u.read_history(), [])
                (u.DATA / "history.json").write_text('[{"date":"2026-12-30","total":1}]')
                self.assertEqual(len(u.read_history()), 1)
            finally:
                u.DATA = old


if __name__ == "__main__":
    unittest.main()
