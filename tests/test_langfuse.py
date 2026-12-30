"""Langfuse connector unit tests (mocks httpx)."""
from __future__ import annotations

from unittest.mock import patch, MagicMock

from app.services.langfuse import LangfuseClient, map_langfuse_trace


def _mock_response(data: dict) -> MagicMock:
    resp = MagicMock()
    resp.raise_for_status = lambda: None
    resp.json.return_value = data
    return resp


def test_health_reachable():
    client = LangfuseClient("https://cloud.langfuse.com", "pk", "sk")
    with patch.object(client._client, "get") as mock_get:
        mock_get.return_value = _mock_response({"status": "ok"})
        result = client.health()
    assert result["reachable"] is True
    client.close()


def test_health_unreachable():
    client = LangfuseClient("https://cloud.langfuse.com", "pk", "sk")
    with patch.object(client._client, "get") as mock_get:
        mock_get.side_effect = Exception("connection refused")
        result = client.health()
    assert result["reachable"] is False
    client.close()


def test_fetch_traces():
    client = LangfuseClient("https://cloud.langfuse.com", "pk", "sk")
    fake_data = {
        "data": [
            {"id": "trace-1", "name": "test-query", "input": "Beijing weather", "status": "SUCCESS"},
            {"id": "trace-2", "name": "another", "input": "Shanghai weather", "status": "ERROR"},
        ]
    }
    with patch.object(client._client, "get") as mock_get:
        mock_get.return_value = _mock_response(fake_data)
        traces = client.fetch_traces(days=1, limit=10)
    assert len(traces) == 2
    assert traces[0]["id"] == "trace-1"
    client.close()


def test_fetch_observations():
    client = LangfuseClient("https://cloud.langfuse.com", "pk", "sk")
    fake_data = {
        "data": [
            {"id": "obs-1", "type": "GENERATION", "name": "gpt-4o", "model": "gpt-4o"},
            {"id": "obs-2", "type": "SPAN", "name": "search"},
        ]
    }
    with patch.object(client._client, "get") as mock_get:
        mock_get.return_value = _mock_response(fake_data)
        obs = client.fetch_observations(trace_id="trace-1")
    assert len(obs) == 2
    client.close()


def test_map_langfuse_trace():
    lf_trace = {
        "id": "trace-123",
        "name": "Beijing weather lookup",
        "input": "Beijing weather tomorrow",
        "output": "12-15°C tomorrow",
        "status": "SUCCESS",
        "totalTokens": 500,
        "totalCost": 0.002,
        "latency": 1200,
        "sessionId": "sess-abc",
    }
    lf_obs = [
        {"type": "GENERATION", "name": "gpt-4o", "model": "gpt-4o", "input": {"q": "weather"}, "output": "12-15°C", "latency": 800},
        {"type": "SPAN", "name": "search", "input": {"q": "Beijing weather"}, "output": {"temp": "12-15"}},
    ]

    mapped = map_langfuse_trace(lf_trace, lf_obs)

    assert mapped["trace_fields"]["external_id"] == "trace-123"
    assert mapped["trace_fields"]["user_query"] == "Beijing weather tomorrow"
    assert mapped["trace_fields"]["final_answer"] == "12-15°C tomorrow"
    assert mapped["trace_fields"]["status"] == "success"
    assert mapped["trace_fields"]["model"] == "gpt-4o"  # Extracted from an observation
    assert mapped["trace_fields"]["total_tokens"] == 500

    assert len(mapped["spans"]) == 2
    assert mapped["spans"][0]["span_type"] == "llm"
    assert mapped["spans"][0]["name"] == "gpt-4o"
    assert mapped["spans"][1]["span_type"] == "thought"
    assert mapped["spans"][1]["name"] == "search"


def test_map_langfuse_trace_error_status():
    lf_trace = {"id": "t1", "status": "ERROR", "input": "test"}
    mapped = map_langfuse_trace(lf_trace, [])
    assert mapped["trace_fields"]["status"] == "failure"
