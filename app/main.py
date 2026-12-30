from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.v1 import (
    badcases,
    calibration,
    ci,
    demo,
    evaluations,
    golden,
    health,
    langfuse,
    monitoring,
    otlp,
    production,
    prompts,
    redteam,
    schedules,
    subscription,
    synthetic,
    templates,
    traces,
)
from app.config import settings
from app.database import Base, engine
from app.services.scheduler import get_scheduler

# Create tables (MVP phase; will be replaced by alembic later)
Base.metadata.create_all(bind=engine)

app = FastAPI(
    title="Agent QA Gate",
    description=(
        "Bring SDET discipline to AI agents. "
        "Go/no-go quality gate before every prompt or model change, "
        "plus runtime drift monitoring.\n\n"
        "- Dual-channel eval: hard rules + LLM-as-judge\n"
        "- Golden case management with bad-case backflow\n"
        "- Trajectory root-cause analysis\n"
        "- CI/CD gate via exit_code\n"
    ),
    version="2.2.0",
    docs_url="/docs",
    openapi_url="/openapi.json",
)

app.include_router(health.router, prefix=settings.api_prefix)
app.include_router(traces.router, prefix=settings.api_prefix)
app.include_router(golden.router, prefix=settings.api_prefix)
app.include_router(evaluations.router, prefix=settings.api_prefix)
app.include_router(badcases.router, prefix=settings.api_prefix)
app.include_router(schedules.router, prefix=settings.api_prefix)
app.include_router(otlp.router, prefix=settings.api_prefix)
app.include_router(templates.router, prefix=settings.api_prefix)
app.include_router(synthetic.router, prefix=settings.api_prefix)
app.include_router(monitoring.router, prefix=settings.api_prefix)
app.include_router(demo.router, prefix=settings.api_prefix)
app.include_router(langfuse.router, prefix=settings.api_prefix)
app.include_router(subscription.router, prefix=settings.api_prefix)
app.include_router(ci.router, prefix=settings.api_prefix)
app.include_router(calibration.router, prefix=settings.api_prefix)
app.include_router(prompts.router, prefix=settings.api_prefix)
app.include_router(production.router, prefix=settings.api_prefix)
app.include_router(redteam.router, prefix=settings.api_prefix)

# Static frontend
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@app.on_event("startup")
def _start_scheduler():
    """Start the scheduler background thread on app startup."""
    get_scheduler().start()


@app.on_event("shutdown")
def _stop_scheduler():
    get_scheduler().stop()


@app.get("/", include_in_schema=False)
def index(request: Request):
    # English UI if ?lang=en, or browser prefers English, or /en alias
    lang = request.query_params.get("lang", "").lower()
    if not lang:
        accept = request.headers.get("accept-language", "").lower()
        if accept.startswith("en"):
            lang = "en"
    if lang == "en" and (STATIC_DIR / "index.en.html").exists():
        return FileResponse(STATIC_DIR / "index.en.html")
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/en", include_in_schema=False)
def index_en():
    """Explicit English entry point for the overseas repo."""
    en_file = STATIC_DIR / "index.en.html"
    if en_file.exists():
        return FileResponse(en_file)
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
