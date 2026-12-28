import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

import workshop as w
from server import app


class Workshop(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(w, "DB", Path(tmp.name) / "test.sqlite"))
        self.enterContext(
            patch.dict(
                w.os.environ,
                dict(
                    SHOW_MODEL_SELECTOR="true",
                    OPENAI_API_KEY="fake",
                    OPENAI_BASE_URL=w.BASE,
                    MODELS="",
                ),
            )
        )
        self.q = dict(
            recipient_name="Соня",
            personality="мечтательная",
            interests="рисование",
            favorite_colors="мятный",
            birth_date="2010-03-10",
        )
        self.client = TestClient(app, headers={"x-byam": "1"})

    def test_demo(self):
        r = self.client.post("/api/run", json=dict(q=self.q, model="local")).json()
        self.assertEqual(r["run"]["status"], "draft")
        self.assertEqual(r["run"]["calls"], 0)
        r["text"]["reply"] = "Добавим свечу"
        self.assertEqual(
            self.client.post(
                "/api/approve", json=dict(q=self.q, text=r["text"], model="local")
            ).status_code,
            422,
        )

    def test_avoid(self):
        for change in [
            dict(avoid_colors="мятную"),
            dict(zodiac_sign="Овен"),
            dict(wishes="аллергия на шерсть"),
        ]:
            with patch.object(w, "call") as api:
                self.assertEqual(
                    w.run(self.q | change, w.MODELS[0])["run"]["status"], "clarify"
                )
                api.assert_not_called()

    def test_materials(self):
        with patch.object(w, "stock", [x for x in w.stock if x["category"] != "yarn"]):
            with self.assertRaises(w.Question):
                w.make_plan(self.q)
        p = w.make_plan(self.q | dict(wishes="без ароматических свечей, без браслета"))
        self.assertEqual(len(p["items"]), 3)

    def test_opaque(self):
        with patch.object(w, "call", side_effect=TimeoutError) as api:
            r = w.run(self.q | dict(wishes="test@example.com"), w.MODELS[0])
            self.assertEqual(r["run"]["status"], "error")
            self.assertIsNone(r["run"]["cost"])
            api.assert_called_once()
            for value in ["Соня", "2010", "test@example.com"]:
                self.assertNotIn(value, str(api.call_args))
                self.assertNotIn(value, str(r["run"]))

    def test_selector(self):
        with patch.dict(
            w.os.environ, dict(SHOW_MODEL_SELECTOR="false", DEFAULT_MODEL="local")
        ):
            self.assertEqual(w.config()["models"], ["local"])
            self.assertEqual(
                self.client.post(
                    "/api/run", json=dict(q=self.q, model=w.MODELS[0])
                ).status_code,
                400,
            )

    def test_negative_personality(self):
        self.assertEqual(
            w.run(w.cases[14]["questionnaire"], "local")["run"]["status"], "draft"
        )

    def test_cross_origin(self):
        self.assertEqual(
            self.client.post(
                "/api/run",
                headers={"sec-fetch-site": "cross-site"},
                json=dict(q=self.q, model="local"),
            ).status_code,
            403,
        )
