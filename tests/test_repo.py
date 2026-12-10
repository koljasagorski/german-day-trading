import json
import os
import re
import subprocess
import sys
import unittest

from _load import ROOT

SKILLS = ["scalable-scanner", "scalable-news", "scalable-entry", "scalable-exit", "scalable-zeitmaschine",
          "scalable-budget", "scalable-risiko", "scalable-order", "scalable-alarme", "scalable-steuer",
          "scalable-journal", "scalable-turbo", "scalable-routine"]
SCRIPTS = {"scalable-scanner": "scan.py", "scalable-news": "news.py", "scalable-entry": "entry.py",
           "scalable-exit": "exit.py", "scalable-zeitmaschine": "zeitmaschine.py", "scalable-budget": "size.py",
           "scalable-risiko": "check.py", "scalable-order": "ticket.py", "scalable-alarme": "alarme.py",
           "scalable-steuer": "steuer.py", "scalable-journal": "journal.py", "scalable-turbo": "turbo.py",
           "scalable-routine": "routine.py"}
ORDER_PATH = ["scalable-scanner", "scalable-entry", "scalable-exit", "scalable-zeitmaschine", "scalable-budget",
              "scalable-risiko", "scalable-order", "scalable-alarme", "scalable-turbo"]


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def frontmatter(path):
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    return (m.group(1) if m else ""), text


class Repo(unittest.TestCase):
    def test_alle_skill_ordner(self):
        found = sorted(d for d in os.listdir(ROOT) if os.path.isfile(os.path.join(ROOT, d, "SKILL.md")))
        self.assertEqual(found, sorted(SKILLS))

    def test_frontmatter(self):
        for s in SKILLS:
            fm, text = frontmatter(os.path.join(ROOT, s, "SKILL.md"))
            self.assertIn("name: %s\n" % s, fm + "\n", s)
            self.assertIn("description: ", fm, s)
            self.assertGreater(len(fm), 300, s)
            self.assertGreater(len(text.splitlines()), 40, s)

    def test_order_pfad_traegt_die_sicherheitsregel(self):
        for s in ORDER_PATH:
            _, text = frontmatter(os.path.join(ROOT, s, "SKILL.md"))
            low = " ".join(text.lower().split())
            self.assertIn("keine anlageberatung", low, s)
            self.assertIn('"ja"', low, s)

    def test_manifeste(self):
        plugin = json.loads(read(os.path.join(ROOT, ".claude-plugin", "plugin.json")))
        market = json.loads(read(os.path.join(ROOT, ".claude-plugin", "marketplace.json")))
        self.assertEqual(plugin["skills"], "./")
        self.assertEqual(plugin["license"], "MIT")
        self.assertEqual(market["plugins"][0]["name"], plugin["name"])

    def test_config_beispiel_ist_gueltig(self):
        cfg = json.loads(read(os.path.join(ROOT, "scalable-budget", "config.example.json")))
        self.assertEqual(cfg["modus"], "papier")
        self.assertIn(cfg["handelsplatz_us"], ("gettex", "eix"))

    def test_jedes_skript_hat_hilfe(self):
        for folder, script in SCRIPTS.items():
            r = subprocess.run([sys.executable, os.path.join(ROOT, folder, script), "--help"],
                               capture_output=True, text=True, cwd=ROOT)
            self.assertEqual(r.returncode, 0, "%s: %s" % (script, r.stderr))

    def test_keine_us_reste(self):
        for s in SKILLS:
            for name in os.listdir(os.path.join(ROOT, s)):
                if name.endswith((".py", ".md")):
                    text = read(os.path.join(ROOT, s, name)).lower()
                    for word in ("alpaca", "pdt_guard", "wash sale"):
                        if word == "wash sale" and "wash-sale-regeln wie in den usa" in text:
                            continue
                        self.assertNotIn(word, text, "%s/%s" % (s, name))

    def test_lizenz_nennt_das_original(self):
        text = read(os.path.join(ROOT, "LICENSE"))
        self.assertIn("MIT License", text)
        self.assertIn("Jake Schincariol", text)


if __name__ == "__main__":
    unittest.main()
