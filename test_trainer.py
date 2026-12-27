#!/usr/bin/env python3
import os
import tempfile
import unittest
from pathlib import Path
from datetime import date, timedelta

os.environ["DATA_FILE"] = os.path.join(tempfile.mkdtemp(), "data.json")
import server


class TrainerTests(unittest.TestCase):
    def test_seed_deck(self):
        data = server.seed_data()
        self.assertEqual(len(data["decks"]), 1)
        self.assertGreaterEqual(len(data["cards"]), 20)
        self.assertTrue(all(c["front"] and c["back"] for c in data["cards"]))

    def test_sm2_good_progression(self):
        c = server.new_card("d", "q", "a")
        server.grade_card(c, "good", date(2026, 12, 15))
        self.assertEqual(c["due"], "2026-12-16")  # +1d
        server.grade_card(c, "good", date(2026, 12, 16))
        self.assertEqual(c["due"], "2026-12-19")  # +3d
        server.grade_card(c, "good", date(2026, 12, 19))
        self.assertEqual(c["interval"], round(3 * 2.5))  # interval * ease

    def test_again_resets_and_lowers_ease(self):
        c = server.new_card("d", "q", "a")
        server.grade_card(c, "good", date(2026, 12, 15))
        server.grade_card(c, "again", date(2026, 12, 16))
        self.assertEqual((c["reps"], c["interval"], c["lapses"]), (0, 0, 1))
        self.assertEqual(c["due"], "2026-12-16")  # still due today
        self.assertLess(c["ease"], 2.5)

    def test_easy_first_interval_and_ease_floor(self):
        c = server.new_card("d", "q", "a")
        server.grade_card(c, "easy", date(2026, 12, 15))
        self.assertEqual(c["interval"], 4)
        for _ in range(20):
            server.grade_card(c, "again", date(2026, 12, 15))
        self.assertGreaterEqual(c["ease"], 1.3)

    def test_parse_import_json_and_csv(self):
        rows = server.parse_import("json", '[{"front":"q","back":"a","tags":"ports"}]')
        self.assertEqual(rows[0]["tags"], "ports")
        rows = server.parse_import("csv", 'front,back,tags\n"q, with comma",a,osi\n')
        self.assertEqual(rows[0]["front"], "q, with comma")
        rows = server.parse_import("csv", "q1,a1\nq2,a2,ports\n")
        self.assertEqual(len(rows), 2)
        with self.assertRaises(ValueError):
            server.parse_import("json", "[]")

    def test_stats_streak_accuracy_weak(self):
        data = server.seed_data()
        today = date(2026, 12, 15)
        for c in data["cards"]:  # seed due = real today; pin to test date
            c["due"] = today.isoformat()
        data["log"] = [
            {"date": "2026-12-13", "card_id": "x", "grade": "good"},
            {"date": "2026-12-14", "card_id": "x", "grade": "again"},
            {"date": "2026-12-15", "card_id": "x", "grade": "easy"},
        ]
        st = server.compute_stats(data, today)
        self.assertEqual(st["streak_days"], 3)
        self.assertEqual(st["accuracy"], 67)
        self.assertEqual(st["due_today"], len(data["cards"]))
        self.assertTrue(st["weak_topics"])

    def test_no_wake_or_fullscreen_in_ui(self):
        html = open(os.path.join(server.BASE_DIR, "index.html")).read().lower()
        for banned in ("wakelock", "requestfullscreen", "open full"):
            self.assertNotIn(banned, html)

    def test_study_all_centered_and_embedded_clears_overlay(self):
        html = open(os.path.join(server.BASE_DIR, "index.html")).read()
        self.assertIn('class="study-actions"', html)
        self.assertIn(".study-actions{display:grid;grid-template-columns:1fr 1fr", html)
        self.assertIn(".study-actions #btnAll{grid-column:1/-1;justify-self:center}", html)
        # v1.1.0: no name header; embedded phone main clears Awake/X
        self.assertIn("html.embedded main{padding-top:calc(env(safe-area-inset-top,0px) + 76px)}", html)

    def test_aero_appification_v110(self):
        html = open(os.path.join(server.BASE_DIR, "index.html")).read()
        # no in-app name/tagline header (shell names the app)
        self.assertNotIn("<h1>", html)
        self.assertNotIn("a few cards a day beats a cram session", html)
        self.assertNotIn("<header>", html)
        # auto light/dark
        self.assertIn("color-scheme:light dark", html)
        self.assertIn("@media (prefers-color-scheme:light)", html)
        # desktop: side nav + full-width grids; phone bottom tab bar kept
        self.assertIn("@media (min-width:900px)", html)
        self.assertIn("grid-template-columns:216px minmax(0,1fr)", html)
        self.assertIn("nav{position:fixed;bottom:0", html)
        self.assertIn("#tab-study.on{grid-template-columns:minmax(0,1.5fr) minmax(300px,.8fr)}", html)
        self.assertIn("repeat(auto-fill,minmax(330px,1fr))", html)
        self.assertIn(".flash{min-height:clamp(320px,52dvh,560px)}", html)
        # small version chip in the side nav, no tagline text
        self.assertIn('<div id="ver"></div>', html)


class ScrollContainer(unittest.TestCase):
    def test_page_is_its_own_scroll_container(self):
        html = (Path(__file__).parent / "index.html").read_text()
        self.assertIn("overflow-y:auto", html)
        self.assertIn("-webkit-overflow-scrolling:touch", html)
        self.assertIn("overscroll-behavior:contain", html)

if __name__ == "__main__":
    unittest.main(verbosity=2)
