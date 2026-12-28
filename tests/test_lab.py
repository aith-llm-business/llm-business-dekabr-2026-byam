import os, tempfile, base64, csv, io
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from fastapi.testclient import TestClient
import workshop as w
import server


class Lab(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(w, "DB", Path(tmp.name) / "run.db"))
        self.enterContext(
            patch.dict(
                os.environ,
                dict(
                    SHOW_MODEL_SELECTOR="true",
                    OPENAI_API_KEY="fake",
                    OPENAI_BASE_URL=w.BASE,
                    MODELS="",
                    CALL_LIMIT="1",
                ),
            )
        )
        self.c = TestClient(server.app, headers={"x-byam": "1"})

    def test_auth(self):
        with patch.object(server, "password", "sample"):
            for path in ["/", "/api/config", "/api/lab", "/static/app.js"]:
                self.assertEqual(self.c.get(path).status_code, 401)
            self.assertEqual(
                self.c.get(
                    "/api/lab",
                    headers={
                        "Authorization": "Basic "
                        + base64.b64encode(b"byam:sample").decode()
                    },
                ).status_code,
                200,
            )

    def test_no_spend(self):
        with patch.object(w, "call") as call:
            self.assertEqual(
                self.c.post("/api/lab", json={"models": [w.MODELS[0]]}).status_code, 400
            )
            w.remaining(True)
            self.assertEqual(
                w.run(w.cases[0]["questionnaire"], w.MODELS[0])["run"]["reason"],
                "Quota",
            )
            call.assert_not_called()

    def test_local(self):
        path = (
            "/api/lab/"
            + self.c.post("/api/lab", json={"models": ["local"]}).json()["id"]
        )
        rows = self.c.get(path).json()
        self.assertEqual(len(rows), 20)
        self.assertIn("questionnaire", rows[0]["sample"])
        self.assertEqual(
            self.c.post(
                path + "/review/" + rows[0]["id"], json={"solved": False}
            ).json()["solved"],
            False,
        )
        self.assertEqual(len(self.c.get(path + "/file/runs.json").json()), 20)
        self.assertNotIn("sample", self.c.get(path + "/file/runs.json").json()[0])
        self.assertEqual(
            len(
                list(
                    csv.DictReader(
                        io.StringIO(self.c.get(path + "/file/runs.csv").text)
                    )
                )
            ),
            20,
        )
        self.assertIn("seconds_p95", self.c.get(path + "/file/summary.csv").text)
        self.assertEqual(self.c.get("/api/lab/ui").status_code, 404)
