import json
import unittest
from unittest import mock

from agent import breaking


def post(i, title, sub="news"):
    return {
        "id": f"gn_{i}",
        "title": title,
        "sub": sub,
        "text": "",
        "ups": 999,
        "comments": 0,
        "created": None,
        "permalink": "",
        "link": "",
        "flair": "",
        "source": "news",
    }


class Grouping(unittest.TestCase):
    def test_same_story_across_outlets(self):
        self.assertTrue(
            breaking.same_story(
                "Trump announces 300% tariffs on Chinese chips - Reuters",
                "Trump announces 300% tariff on Chinese chips - CNBC",
            )
        )
        self.assertFalse(breaking.same_story("Fed holds rates steady - Reuters", "Ohio State beats Michigan - ESPN"))

    def test_group_collects_outlets(self):
        g = breaking.group(
            [
                post(1, "Nvidia stock plunge triggers Nasdaq fall - CNBC"),
                post(2, "Nvidia stock plunge triggers Nasdaq fall - Yahoo Finance"),
                post(3, "Brazil's Lula meets Xi in Beijing - BBC"),
            ]
        )
        self.assertEqual(len(g), 2)
        self.assertEqual(g[0]["outlets"], ["CNBC", "Yahoo Finance"])


class Scoring(unittest.TestCase):
    def test_parts_add_up(self):
        it = {
            "title": "Nvidia halts shipments to China - Reuters",
            "outlets": ["Reuters", "CNBC", "AP"],
            "confirmed": [{}],
        }
        sc, parts = breaking.score(7, it, ["NVDA"])
        self.assertEqual(parts, {"model": 7, "outlets": 1, "confirmed": 1, "you hold it": 1})
        self.assertEqual(sc, 10)

    def test_opinion_pushed_down(self):
        sc, parts = breaking.score(7, {"title": "Is it time to buy Nvidia stock? - Motley Fool", "outlets": []}, [])
        self.assertEqual(parts["opinion/preview"], -3)
        self.assertEqual(sc, 4)


class Diversity(unittest.TestCase):
    def test_third_story_on_same_subject_pushed_down(self):
        recent = [
            {"title": "Nvidia delays its 10-Q filing - Reuters", "cat": "markets"},
            {"title": "Nvidia CEO testifies in Delaware court - CNBC", "cat": "markets"},
        ]
        sc, parts = breaking.score(
            8, {"title": "Nvidia shares slide in Asia trading - Bloomberg", "cat": "markets"}, [], recent
        )
        self.assertEqual(parts.get("same subject again"), -2)
        sc2, parts2 = breaking.score(
            8, {"title": "SpaceX launches Starship test flight - AP", "cat": "science"}, [], recent
        )
        self.assertNotIn("same subject again", parts2)

    def test_crowded_category(self):
        recent = [{"title": f"Story {i} about markets", "cat": "markets"} for i in range(3)]
        _, parts = breaking.score(7, {"title": "Dow closes at record high - CNBC", "cat": "markets"}, [], recent)
        self.assertEqual(parts.get("lots of markets"), -1)

    def test_title_case_words_are_not_names(self):
        common = breaking.common_words(["stocks fall more than expected", "prices are down"])
        self.assertEqual(breaking.names("Nvidia Stock Is Down More Than 40% - Motley Fool", common), {"nvidia"})

    def test_lanes_interleaved(self):
        lanes = {"WORLD": ["w1", "w2"], "SCIENCE": ["s1", "s2"]}
        fake = lambda url, params, lane, per, age: [
            {"id": t, "title": t} for t in lanes.get(url.rsplit("/", 1)[-1], [])
        ]
        with mock.patch.object(breaking, "_gnews", fake), mock.patch.object(breaking, "_holdings", lambda: []):
            out = breaking.fetch_news({}, {"sections": ["WORLD", "SCIENCE"], "topics": []})
        self.assertEqual([p["id"] for p in out], ["w1", "s1", "w2", "s2"])


class Poll(unittest.TestCase):
    def setUp(self):
        self.state = {"seen": {}, "items": [], "sent": []}
        self.patches = [
            mock.patch.object(breaking, "_load", lambda: self.state),
            mock.patch.object(breaking, "_save", lambda s: None),
            mock.patch.object(breaking, "_holdings", lambda: []),
            mock.patch.object(breaking, "_watch", lambda cfg: []),
            mock.patch.object(breaking, "confirm", lambda t: []),
            mock.patch.object(breaking, "fetch", lambda *a, **k: []),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def run_with(self, posts, scores):
        fn = lambda prompt: json.dumps([{"id": i, "score": sc, "why": "x", "topic": "t"} for i, sc in scores.items()])
        with mock.patch.object(breaking, "fetch_news", lambda cfg, b: posts):
            return breaking.poll({"breaking": {"keep_at": 6}}, llm_fn=fn)

    def test_dupes_become_one_row_and_repeats_merge(self):
        added = self.run_with(
            [
                post(1, "Fed cuts rates by half a point - Reuters"),
                post(2, "Fed cuts rates by half a point - CNBC"),
                post(3, "Five stocks to watch this week - Motley Fool"),
            ],
            {"gn_1": 8, "gn_3": 7},
        )
        self.assertEqual([a["id"] for a in added], ["gn_1"])  # the week-ahead piece fell under keep_at
        self.assertEqual(added[0]["outlets"], ["Reuters", "CNBC"])
        self.assertEqual(self.run_with([post(4, "Fed cuts rates by half a point - AP")], {}), [])
        self.assertEqual(self.state["items"][0]["outlets"], ["Reuters", "CNBC", "AP"])
        self.assertEqual(self.state["items"][0]["parts"].get("outlets"), 1)


if __name__ == "__main__":
    unittest.main()
