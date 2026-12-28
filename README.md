# Agent QA Gate

> Bring SDET discipline to AI agents. A 30-second go/no-go gate before every prompt or model change.

You changed a prompt. Swapped a model. Refactored a tool. **Did outputs get better or worse?**

If your answer is "I'll eyeball a few conversations and probably ship it anyway," this tool is for you.

Agent QA Gate turns "feels right" into a `exit_code: 0` or `1`. CI merges only when the gate is green.

## The dogfood story

We built an in-house multi-agent system (supervisor + 6 specialist roles) and ran it against 8 hand-written golden cases.

**Result: 0/8 passed.**

We dug into the traces expecting hallucinations or tool errors. What we found was worse — the agent wasn't writing code at all. It was writing design documents. The `tools` list said `code_writer`, `code_linter`, but those tools were never registered. The agent only knew how to call an LLM and format the output as markdown.

Without this gate, we would have called it "v1 ready."

That's why we built the gate. Now we run 18 real scenarios (happy path / buggy / security / mixed) on every change.

## What you get

### Before you ship (the gate)

| Capability | What it does |
|---|---|
| **One-call gate** | `POST /evaluations/gate/run` — pulls recent traces, returns go/no-go in 30s |
| **Dual-channel eval** | Hard rules (status / tool sequence / keywords) **+** LLM-as-judge for semantic correctness |
| **Golden cases** | Define "correct" once: expected tools, expected answer shape, expected judge rubric |
| **CI/CD block** | Returns `exit_code`. GitHub Actions turns red on failure. |
| **Slack alert** | On no-go, a colored card lands in your channel with pass rate + top 8 failures |

### While it runs (the monitoring)

| Capability | What it does |
|---|---|
| **Trace ingestion** | Langfuse / OTLP HTTP / manual POST — three entry points |
| **Trajectory analysis** | Auto-detects: low tool success, redundant calls, loops, too many steps, slow steps |
| **Hallucination & refusal diagnostics** | LLM judge flags fabricated facts and over-conservative refusals |
| **Drift detection** | Today vs. 7-day baseline, `|z| > 2` fires an alert |
| **Bad case backflow** | Failed traces become reviewable golden candidates. Human review calibrates the set. |
| **Model comparison** | Fisher exact test across model groups on the same golden set |

## 5-minute quickstart

```bash
git clone https://github.com/changliang23/Yunxuan_Agent_QA.git
cd agent-qa

python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

cp .env.example .env
python -m scripts.seed "My Company"   # prints tenant_id + api_key

uvicorn app.main:app --reload --port 8765
```

Open http://localhost:8765/docs for the OpenAPI playground.

### The actual loop

```bash
# Ingest a trace (your agent just finished a turn)
curl -X POST http://localhost:8765/api/v1/traces \
  -H "Authorization: Bearer $API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "user_query": "Refund my order #1234",
    "final_answer": "Sorry, I cannot help with that.",
    "spans": [
      {"name": "lookup_order", "status": "ok", "sequence": 0},
      {"name": "refund_tool", "status": "error", "sequence": 1}
    ]
  }'

# Run the gate
curl -X POST http://localhost:8765/api/v1/evaluations/gate/run \
  -H "Authorization: Bearer $API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"limit": 50, "min_pass_rate": 0.9}'
# → {"go": false, "exit_code": 1, "summary": {...}, "failures": [...]}
```

## CI/CD example

```yaml
# .github/workflows/agent-qa.yml
name: Agent QA Gate
on: [push]

jobs:
  qa:
    runs-on: ubuntu-latest
    steps:
      - name: Gate
        run: |
          curl -X POST https://qa.your-team.com/api/v1/evaluations/gate/run \
            -H "Authorization: Bearer ${{ secrets.QA_API_KEY }}" \
            -H "Content-Type: application/json" \
            -d '{"limit": 50, "min_pass_rate": 0.9}' \
            | jq -e '.exit_code == 0'
```

Non-zero exit code = red pipeline = blocked merge.

## Slack alert setup

Add an [incoming webhook](https://api.slack.com/messaging/webhooks) to your channel, then:

```bash
# .env
SLACK_WEBHOOK_URL=https://hooks.slack.com/services/XXX/YYY/ZZZ
```

On gate failure, a red card lands in channel with pass rate, top reasons, and up to 8 failure details. No webhook configured = silent skip (good for local dev).

## SDK

```typescript
// TypeScript (Node 18+, zero dependencies)
import { QAClient } from "@yunxuan/agent-qa";

const qa = new QAClient({
  baseUrl: "http://localhost:8765",
  apiKey: process.env.QA_API_KEY!,
});

await qa.trace({
  userQuery: "Refund my order #1234",
  finalAnswer: "Processing your refund now.",
  spans: [
    { name: "lookup_order", status: "ok" },
    { name: "refund_tool", status: "ok" },
  ],
});

const gate = await qa.gate({ limit: 50, minPassRate: 0.9 });
if (!gate.go) process.exit(1);
```

```python
# Python (also zero-dependency, urllib only)
from yunxuan_qa import QAClient

qa = QAClient(base_url="http://localhost:8765", api_key=API_KEY)

qa.trace(
    user_query="Refund my order #1234",
    final_answer="Processing your refund now.",
    spans=[{"name": "lookup_order", "status": "ok"}],
)

gate = qa.gate(limit=50, min_pass_rate=0.9)
if not gate["go"]:
    raise SystemExit(1)
```

## API surface

All endpoints take `Authorization: Bearer <api_key>`, prefix `/api/v1`.

| Method | Path | Purpose |
|---|---|---|
| POST | `/traces` | Ingest a trace (idempotent by external_id) |
| POST | `/otlp/v1/traces` | OTLP HTTP JSON (OpenTelemetry compatible) |
| POST | `/golden` / GET `/golden` | Manage golden cases |
| **POST** | **`/evaluations/gate/run`** | **One-call go/no-go** |
| POST | `/evaluations/gate` | CI gate with explicit trace_ids, returns exit_code |
| POST | `/evaluations/batch` | Batch evaluation |
| GET | `/evaluations/runs` | Run history |
| GET | `/evaluations/compare` | Cross-model comparison (Fisher test) |
| POST | `/schedules` | Cron-based regression |
| POST | `/badcases/runs/{id}/backflow` | Failures → reviewable golden candidates |
| GET | `/monitoring/daily` | Daily quality / latency / cost aggregates |
| GET | `/monitoring/drift` | Drift alerts (vs 7-day baseline) |

## Design principles

1. **The gate is the product.** Dashboards are nice. Blocking a bad release is the job.
2. **Dual-channel by default.** Hard rules catch structural bugs (wrong tool, missing step). LLM judge catches semantic ones (right shape, wrong fact). Neither alone is enough.
3. **Self-host friendly.** SQLite out of the box. Bring your own Postgres later. No vendor lock-in.
4. **Traces are your data.** We don't train on them. You ingest, you own.
5. **Quiet by default.** No alert fires unless you configure a webhook. Local dev stays boring.

## Tech stack

- Python 3.12+, FastAPI (async)
- SQLAlchemy 2.0 + SQLite (Postgres-ready)
- Pydantic v2
- No frontend framework — single-page HTML + hash router
- pytest + httpx

## Why another eval tool?

Langfuse, Braintrust, DeepEval, Promptfoo — they're all good. They do observability and offline eval well.

We do something narrower: **the QA veteran's methodology** — golden case discipline, bad case backflow, trajectory root-cause analysis, runtime drift detection. The stuff ML teams don't think to build because they didn't come up through QA.

This isn't an eval platform. It's **"don't ship on vibes"** as a service.

## License

MIT. Self-host, fork, ship. We monetize hosted cloud later — the core stays open.

## Changelog

### v0.3.1 — Hidden bug fixes

Ran the full endpoint surface end-to-end and fixed five issues:

- **P0-1 Inverted monitoring metric**: `GET /monitoring/daily` returned `hallucination_rate`, but the value was actually the hallucination-check **pass rate** (passed=True = no hallucination = healthy). Three healthy traces returned `hallucination_rate=1.0`, which a dashboard would render as "100% hallucinating". Renamed to `hallucination_pass_rate`; per-trace fields renamed from `hallucination/refusal` to `hallucination_passed/hallucination_score/refusal_passed/refusal_score`. Drift alerts are unaffected (they only watch `quality_score` and `total_cost_usd`).
- **P1-1 Missing schedules auth**: `POST/GET/DELETE /schedules` had no `Depends(get_current_tenant)` — any caller could list/delete/trigger any tenant's jobs. Now requires API key + per-tenant isolation (job not owned by tenant returns 404). `POST /schedules/webhook/{job_id}` stays open (external CI), but set `webhook_token` in job.metadata for production.
- **P1-2 Diagnose couldn't re-run**: `POST /monitoring/diagnose` only diagnosed traces with `quality_diagnostics IS NULL` — after a judge prompt upgrade or correction you couldn't re-run. Added `force: bool = False` parameter to skip the filter.
- **P2-1 Docstring drift**: `/monitoring/drift` docstring said "past 7 days |z| > 2", actual implementation is 14 days 3σ. Aligned.
- **P2-2 Synthetic ratio unvalidated**: `easy_ratio + medium_ratio + hard_ratio` not summing to 1 silently produced skewed cases. Added a `model_validator` to auto-normalize.

### v0.3.0 — Reproducible evaluation runs

- **Golden case versioning**: each case carries a `version`, bumped on edit.
- **Run manifest snapshot**: every evaluation run freezes three pieces — the set of golden case versions it asserted against, a sha256 of the judge prompt, and the judge model. Fetch `GET /evaluations/runs/{id}` to inspect it. Historical runs stay reproducible even after a case or prompt is later edited.
- This is the "don't trust a pass you can't reconstruct" guardrail — the kind of thing that bites you six months in when you tweak a prompt and can't tell whether last quarter's gate was actually valid.

## Status

Early. APIs may shift. Star if the problem resonates; open an issue if it doesn't.
