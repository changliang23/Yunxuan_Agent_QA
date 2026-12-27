# Show HN Post — Agent QA Gate

> Ready-to-copy draft for Hacker News. Pick one title, paste the body.
> Post timing: Tue/Wed 7-9 AM EST (Tue 10 PM – Wed noon Beijing time).

---

## Candidate titles (pick one)

**Primary recommendation:**
```
Show HN: A go/no-go quality gate for AI agents — our own agent went 0/8
```

Alternatives (if primary flops, retry in 3 weeks):
```
Show HN: Our multi-agent was writing design docs, not code. So we built a gate
Show HN: Ship AI agents on evidence, not vibes (MIT, self-hosted)
```

Avoid:
- ❌ "Yunxuan Agent QA Platform" (SaaS smell)
- ❌ "Open-source Langfuse alternative" (HN hates benchmarking)
- ❌ Chinese brand name up front

---

## Body (copy-paste this)

```
We built a multi-agent system to write code. On our first dogfood run, it
failed all 8 golden cases — it was writing design documents, not code. The
tools (code_writer, code_linter) were listed in the prompt but never actually
registered. It could only call an LLM and format the output as markdown.

We would have shipped it.

So we built this. After every prompt change or model swap, one call pulls
recent traces and returns go/no-go. The loop:

  1. Hard rules first — did it call the right tools? hit status=ok? took the
     expected tool sequence? (deterministic, no LLM needed)
  2. LLM-as-judge second — semantic correctness on top of shape
  3. Failures automatically become reviewable "bad cases" — human accepts,
     it becomes a golden case for the next run
  4. Every run freezes a snapshot — the exact golden case versions, a hash of
     the judge prompt, and the judge model. Six months later you can still
     reconstruct what you actually gated on, even after editing cases or
     swapping models. A "pass" you can't reproduce is a pass you can't trust.
  5. Runtime monitoring on top — hallucination rate, refusal rate, tool-
     error rate, drift vs 7-day baseline (|z| > 2 fires an alert)

CI reads exit_code. Slack/Feishu webhooks push a colored card on no-go.
Trajectory analyzer flags loops, redundant calls, slow steps.

Self-hosted, SQLite out of the box, MIT. TS + Python SDKs (~30 lines each,
zero deps — Node 18 fetch / Python urllib). docker compose up --build and
you're on :8765 in 30 seconds.

Why another eval tool? Langfuse / Braintrust / DeepEval / Promptfoo all
do observability and offline eval well. This is narrower — it's the QA-
veteran loop: golden case discipline, bad-case backflow, runtime drift.
Stuff ML teams don't think to build because they didn't come up through QA.

We're a small team in Shanghai. English docs because the problem isn't
China-specific.

Repo: https://github.com/changliang23/Yunxuan_Agent_QA
Live demo: https://qa.yunxuan.net.cn/en (no signup needed for the demo gate)

Star if the problem resonates. Would love feedback on what eval gaps you
hit in production.
```

---

## Predicted comments — prepared replies

Have these ready in the first 2 hours. Don't copy-paste verbatim — paraphrase.

### "How is this different from Langfuse / Braintrust?"

> They do observability + offline eval really well. We do the QA loop:
> bad-case backflow into golden set, trajectory root-cause analysis
> (loops / redundant calls / slow steps), and runtime drift vs a 7-day
> baseline. Narrower on purpose — we're not trying to be a platform.

### "LLM-as-judge is unreliable"

> Agreed. Hard rules are the primary channel — they're deterministic.
> The judge only fires on semantic checks (right shape, wrong fact). You
> can disable it entirely via config and the gate still works.

### "If I edit a golden case, do historical runs become meaningless?"

> No — every run stores an immutable manifest: which golden case versions it
> asserted against, a sha256 of the judge prompt, and the judge model. Edit a
> case now and the old run still tells you exactly what was gated on then.
> That's the "a pass you can't reproduce is a pass you can't trust" guardrail.

### "Another eval tool? The space is crowded."

> Fair. We're not trying to win on breadth. It's the 30-line gate I wished
> I had on my own agent — the one that caught us shipping design docs.
> Self-host it, ignore the cloud, or fork it.

### "Why Python/FastAPI? Why not TS?"

> FastAPI was 200 lines for what we needed. We ship a zero-dep TS SDK too
> (Node 18 fetch). PRs welcome if you want to swap the backend.

### "Data privacy?"

> Self-hosted SQLite on your machine. Cloud hosted is a future option,
> not required. Traces stay with you.

### "Chinese team / China-based?"

> Yes, Shanghai. English docs + English UI because the problem (agents
> shipping broken) isn't geography-specific. No data leaves your machine
> unless you opt into the cloud.

### "How do you plan to make money?"

> Hosted cloud later — managed instance, Slack integration, multi-tenant,
> scheduled regression. Core stays MIT. Not building SSO/RBAC/SOC2 —
> that's not our market.

---

## Pre-launch checklist

- [ ] GitHub repo live, English README first screen
- [ ] At least 3-5 days of commit history (not push-then-post)
- [ ] Issues open with 1-2 "good first issue" labels
- [ ] `docker compose up --build` verified working on a clean machine
- [ ] Live demo URL (`/en` route) reachable without auth
- [ ] 15-20 second GIF of the gate running, embedded in README top
- [ ] HN account has existing karma (new accounts get drowned)
- [ ] Post at Tue 7-9 AM EST; stay online for 2 hours
- [ ] Each comment gets a reply within 30 min
- [ ] Bug reports → fix live → reply "fixed, thanks" (biggest HN upvote driver)

---

## If it flops

- 5-50 upvotes: normal for first Show HN. Wait 3 weeks, retry with a
  different title.
- Don't post again within 1 week — HN flags accounts that spam.
- Long-tail matters: a Tweet / Reddit r/LocalLLaMA mention a month later
  can revive it.

---

## Notes on tone

- Don't say "revolutionary", "AI-native", "enterprise-grade"
- Don't mention pricing numbers
- Don't argue with downvoters
- Do admit: "we would have shipped it" — that line is the hook
- Do be a person, not a company
