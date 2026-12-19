# Open Source Boundary

This project uses an **open-core + paid cloud** model. The open source part earns GitHub stars as acquisition; the paid part closes the loop.

## Open source (MIT, free to use / self-host)

| Module | Path | What it does |
|---|---|---|
| Golden case management | `app/api/v1/golden.py` | Defines "what counts as correct" |
| Bad case backflow | `app/api/v1/badcases.py` | Failing trace → human review → calibrate golden set |
| Trajectory analysis | `app/services/trajectory.py` | Auto-diagnoses 7 classes of issues |
| Hard-rule evaluation | `app/services/evaluator.py` | Deterministic checks on status / tools / keywords |
| Ingest SDK | `sdk/python/` | Report a trace in three lines |
| Single-machine gate | `POST /evaluations/gate` | Point at trace_ids for a CI gate |

**You can**: self-host, wire up your own agent, define your own goldens, run the open gate. Completely free.

## Paid cloud ($19–59 / month)

| Capability | Why it costs money |
|---|---|
| One-call gate `gate/run` | Auto-pulls recent traces + dual-channel LLM judge |
| Slack alerts | Push a colored card to the channel on fail to block release |
| Runtime quality monitoring | Quality trends + hallucination / refusal diagnosis + drift alerts |
| Langfuse import | Zero migration cost |
| Industry template library | 50 customer-service cases out of the box |
| Scheduled regression | Runs on a cron automatically |

## Why this split

Langfuse / promptfoo already nailed "observability" and "offline eval". What we open source is the **QA-veteran methodology** (golden management + bad-case backflow + trajectory diagnosis); what we charge for is the **"don't ship broken, don't drift in prod" closed loop** — that's the thing small teams will pay monthly for.

Open edition earns stars, paid edition earns money. We are not building an enterprise tier (SSO / RBAC / SOC2) — that's not our market.
