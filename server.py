import os, secrets, base64
from fastapi.responses import Response
from lab import router, lock
from typing import Annotated

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

import workshop as w

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["localhost", "127.0.0.1", "testserver"]
    + (
        [os.getenv("PUBLIC_HOST", "byam.rocao.ru")]
        if os.getenv("TEAM_PASSWORD")
        else []
    ),
)
app.mount("/static", StaticFiles(directory=w.ROOT / "static"))
app.include_router(router)
password = os.getenv("TEAM_PASSWORD", "")
if os.getenv("TEAM_MODE") == "1" and len(password) < 20:
    raise RuntimeError("TEAM_PASSWORD required")


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    recipient_name: str = Field("", max_length=60)
    personality: str = Field("", max_length=500)
    interests: str = Field("", max_length=500)
    favorite_colors: str = Field("", max_length=150)
    avoid_colors: str = Field("", max_length=150)
    eye_color: str = Field("", max_length=80)
    occasion: str = Field("", max_length=120)
    birth_date: str = Field("", max_length=10)
    zodiac_sign: str = Field("", max_length=20)
    appearance_wishes: str = Field("", max_length=300)
    wishes: str = Field("", max_length=500)


class Payload(BaseModel):
    q: Form
    model: str
    text: dict[str, Annotated[str, Field(max_length=1100)]] | None = None


@app.middleware("http")
async def guard(req: Request, call_next):
    if password:
        expected = b"Basic " + base64.b64encode(("byam:" + password).encode())
        if not secrets.compare_digest(
            req.headers.get("authorization", "").encode(), expected
        ):
            return Response(
                status_code=401, headers={"WWW-Authenticate": 'Basic realm="BYAM"'}
            )
    if req.method == "POST" and (
        req.headers.get("x-byam") != "1"
        or req.headers.get("sec-fetch-site", "same-origin") != "same-origin"
    ):
        return Response(status_code=403)
    res = await call_next(req)
    res.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
    )
    res.headers["Cache-Control"] = "private, no-store"
    return res


@app.get("/")
def home():
    return FileResponse(w.ROOT / "static/index.html")


@app.get("/api/config")
def settings():
    return w.config()


@app.post("/api/run")
def generate(p: Payload):
    if p.model not in w.config()["models"]:
        raise HTTPException(400, "Недоступная модель")
    if not lock.acquire(False):
        raise HTTPException(429, "Уже идёт генерация. Дождитесь результата.")
    try:
        return w.run(p.q.model_dump(), p.model)
    finally:
        lock.release()


@app.post("/api/approve")
def approve(p: Payload):
    try:
        plan = w.make_plan(p.q.model_dump())
        w.validate(p.q.model_dump(), p.text or {})
        return dict(plan=plan, text=p.text)
    except (ValueError, w.Question) as e:
        raise HTTPException(422, str(e))
