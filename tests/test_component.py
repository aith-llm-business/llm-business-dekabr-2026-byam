"""Structural tests independent of the relevance benchmark."""
import copy
import unittest
from src.context_builder import ContextBuilder, read_json, ROOT
from evaluate import measure

class ContextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.builder=ContextBuilder()
    def test_empty(self):
        c=self.builder.build({})
        for key in ("archetype","palette","eye_color","appearance_detail","zodiac"):
            self.assertEqual(c[key]["status"],"insufficient_data")
            self.assertEqual(c[key]["items"],[])
    def test_unknown_does_not_return_random_candidates(self):
        c=self.builder.build({"personality":["квазипротокол"],"favorite_colors":["ультракварц"]})
        self.assertEqual(c["archetype"]["status"],"no_match")
        self.assertFalse(c["archetype"]["items"])
        self.assertEqual(c["palette"]["status"],"no_match")
    def test_compatibility_and_detail_slots(self):
        c=self.builder.build(read_json(ROOT/"examples/questionnaire_01.json"))
        for a in c["archetype"]["items"]:
            for power in a["superpowers"]["items"]:
                self.assertIn(a["id"],power["compatible_archetypes"])
                self.assertGreater(power["score"],0)
        slots=[r["slot"] for r in c["appearance_detail"]["items"]]
        self.assertEqual(len(slots),len(set(slots)))
        self.assertLessEqual(len(c["archetype"]["items"]),3)
    def test_palette_conflict_normalized(self):
        c=self.builder.build({"favorite_colors":["розовый"],"avoid_colors":["розовая"]})
        self.assertEqual(c["palette"]["status"],"conflict")
        self.assertFalse(c["palette"]["items"])
    def test_palette_exclusions(self):
        c=self.builder.build({"favorite_colors":["розовый"],"avoid_colors":["красный"]})
        for r in c["palette"]["items"]:
            self.assertNotIn("красный",[col["name"] for col in r["colors"]])
    def test_inflected_color_exclusions(self):
        for form in ("красных", "красную", "красным"):
            with self.subTest(form=form):
                context = self.builder.build({
                    "favorite_colors": ["розовую"],
                    "avoid_colors": [form],
                })
                palettes = context["palette"]["items"]
                self.assertTrue(palettes)
                self.assertTrue(all(
                    color["name"] != "красный"
                    for palette in palettes for color in palette["colors"]
                ))
                conflict = self.builder.build({
                    "eye_color": "красный", "avoid_colors": [form],
                })
                self.assertEqual(conflict["eye_color"]["status"], "conflict")

    def test_zodiac_date_validation(self):
        for d,expected,status in [("2024-02-29","ZOD_12","ok"),("2023-02-29",None,"invalid_input"),
                                  ("2024-12-22","ZOD_10","ok"),("2025-01-19","ZOD_10","ok"),
                                  ("2025-01-20","ZOD_11","ok")]:
            c=self.builder.build({"birth_date":d})["zodiac"]
            self.assertEqual(c["status"],status)
            self.assertEqual([r["id"] for r in c["items"]],[expected] if expected else [])
    def test_zodiac_conflict(self):
        c=self.builder.build({"birth_date":"2025-03-21","zodiac_sign":"Рыбы"})
        self.assertEqual(c["zodiac"]["status"],"conflict")
    def test_malformed_input(self):
        for q in ([],{"personality":1},{"favorite_colors":[3]}):
            with self.assertRaises(ValueError):
                self.builder.build(q)
    def test_determinism_and_no_input_mutation(self):
        q=read_json(ROOT/"examples/questionnaire_01.json")
        original=copy.deepcopy(q)
        self.assertEqual(self.builder.build(q),self.builder.build(q))
        self.assertEqual(q,original)
    def test_corpus_and_benchmark_integrity(self):
        cases=read_json(ROOT/"tests/test_cases.json")
        self.assertEqual(len(cases),20)
        result=measure(self.builder,cases)
        self.assertEqual(result["case_count"],20)
        for r in result["cases"]:
            self.assertTrue(all(r["invariants"].values()),r["id"])

if __name__=="__main__":
    unittest.main()
