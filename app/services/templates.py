"""Industry template loader.

Loads prebuilt templates from every .json file under data/templates/ for one-click tenant import.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_TEMPLATES_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "templates"


def _load_all() -> dict[str, Any]:
    """Merge all json files under data/templates/."""
    merged: dict[str, Any] = {"industries": {}, "multiturn_suites": []}
    for f in sorted(_TEMPLATES_DIR.glob("*.json")):
        with open(f, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        # Single-file format: either {industries: {...}} or a flat {cases: [...]}
        if "industries" in data:
            merged["industries"].update(data["industries"])
        if "multiturn_suites" in data:
            merged["multiturn_suites"].extend(data["multiturn_suites"])
        # Flat format (e.g. customer_service_50.json): directly an industry
        if "cases" in data and "industry_id" in data:
            merged["industries"][data["industry_id"]] = {
                "name": data.get("name", data["industry_id"]),
                "description": data.get("description", ""),
                "cases": data["cases"],
            }
    return merged


def load_templates(path: str | Path | None = None) -> dict[str, Any]:
    if path:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return _load_all()


def list_industries(path: str | Path | None = None) -> list[dict[str, Any]]:
    """Returns [{industry_id, name, description, case_count}]."""
    data = load_templates(path)
    result = []
    for ind_id, ind in data.get("industries", {}).items():
        result.append({
            "industry_id": ind_id,
            "name": ind.get("name", ind_id),
            "description": ind.get("description", ""),
            "case_count": len(ind.get("cases", [])),
        })
    return result


def list_multiturn_suites(path: str | Path | None = None) -> list[dict[str, Any]]:
    data = load_templates(path)
    return [
        {
            "suite_id": s["suite_id"],
            "industry": s.get("industry", ""),
            "description": s.get("description", ""),
            "turn_count": len(s.get("turns", [])),
        }
        for s in data.get("multiturn_suites", [])
    ]


def get_industry_cases(industry_id: str, path: str | Path | None = None) -> list[dict[str, Any]]:
    data = load_templates(path)
    ind = data.get("industries", {}).get(industry_id)
    if not ind:
        raise KeyError(f"industry {industry_id} not found")
    return ind.get("cases", [])


def get_multiturn_suite(suite_id: str, path: str | Path | None = None) -> dict[str, Any]:
    data = load_templates(path)
    for s in data.get("multiturn_suites", []):
        if s["suite_id"] == suite_id:
            return s
    raise KeyError(f"suite {suite_id} not found")
