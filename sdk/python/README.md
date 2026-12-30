# yunxuan-qa

The official Python client for the Yunxuan Agent QA platform. **Zero dependencies**
(standard library only); report your agent execution traces to the QA platform in
three lines of code.

## Install

```bash
pip install yunxuan-qa
```

## Three-line quickstart

```python
from yunxuan_qa import QAClient

qa = QAClient(api_key="sk-your-key", base_url="https://qa.yunxuan.net.cn")

qa.trace(
    user_query="How is the weather in Beijing tomorrow?",
    final_answer="Beijing sunny tomorrow, 25C",
    spans=[
        {"span_type": "tool", "name": "weather", "input": {"city": "Beijing"}, "output": {"temp": 25}},
    ],
    model="gpt-4",
    duration_ms=1200,
)
```

## Run the release gate

```python
report = qa.gate(limit=50, min_pass_rate=0.9)
if report["go"]:
    print("OK to release")
else:
    print("Release blocked:", report["reasons"])
```

## span fields

| Field | Description |
|---|---|
| `span_type` | `llm` / `tool` / `thought` / `action` |
| `name` | tool name or model name |
| `input` / `output` | dict |
| `latency_ms` / `tokens` | optional |
| `error` | error message (if present, counts as a tool failure) |

## Why zero dependencies

We do not force httpx/requests onto your project. QA reporting is a side-channel;
it should not bloat your main dependency tree. Even when it fails, only the report
is lost -- your agent keeps running.
