"""行业模板加载测试。"""
from __future__ import annotations

import pytest

from app.services.templates import (
    get_industry_cases,
    get_multiturn_suite,
    list_industries,
    list_multiturn_suites,
    load_templates,
)


def test_load_templates_file_exists():
    data = load_templates()
    assert "industries" in data
    assert "multiturn_suites" in data


def test_list_industries():
    inds = list_industries()
    ids = {i["industry_id"] for i in inds}
    assert "weather" in ids
    assert "customer_service" in ids
    assert "legal" in ids
    assert "customer_service_pro" in ids  # 50 例客服包
    for ind in inds:
        assert ind["case_count"] > 0


def test_customer_service_pro_has_50():
    cases = get_industry_cases("customer_service_pro")
    assert len(cases) == 50


def test_get_weather_cases():
    cases = get_industry_cases("weather")
    assert len(cases) == 3
    assert cases[0]["case_id"].startswith("weather_")
    # 每个 case 都有 user_query 和 expected_status
    for c in cases:
        assert c["user_query"]
        assert "expected_status" in c


def test_get_industry_not_found():
    with pytest.raises(KeyError):
        get_industry_cases("nonexistent")


def test_list_multiturn_suites():
    suites = list_multiturn_suites()
    assert len(suites) == 3
    ids = {s["suite_id"] for s in suites}
    assert "weather_followup_chain" in ids
    assert "cs_escalation_flow" in ids
    assert "legal_pressure_test" in ids
    for s in suites:
        assert s["turn_count"] >= 2


def test_get_multiturn_suite_weather():
    suite = get_multiturn_suite("weather_followup_chain")
    assert len(suite["turns"]) == 3
    assert suite["turns"][0]["turn_index"] == 1
    # 第二轮不应该重复问城市（依赖上下文）
    assert "context" in suite["turns"][1].get("description", "").lower() or "上一轮" in suite["turns"][1].get("description", "")


def test_get_multiturn_suite_not_found():
    with pytest.raises(KeyError):
        get_multiturn_suite("nope")
