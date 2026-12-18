# @yunxuan/agent-qa

Official TypeScript SDK for [Agent QA Gate](../../README.md).

Zero dependencies. Uses Node's built-in `fetch` (Node 18+).

## Install

```bash
npm install @yunxuan/agent-qa
# or
pnpm add @yunxuan/agent-qa
# or
yarn add @yunxuan/agent-qa
```

## Usage

```ts
import { QAClient } from "@yunxuan/agent-qa";

const qa = new QAClient({
  apiKey: process.env.QA_API_KEY!,
  baseUrl: "http://localhost:8765", // optional, defaults to localhost
});

// Report a trace after your agent finishes a turn
await qa.trace({
  userQuery: "Refund my order #1234",
  finalAnswer: "Processing your refund now.",
  spans: [
    { name: "lookup_order", span_type: "tool", input: { order_id: "1234" } },
    { name: "refund_tool", span_type: "tool", status: "ok" as never },
  ],
  model: "gpt-4o-mini",
});

// Run the go/no-go gate in CI
const gate = await qa.gate({ limit: 50, minPassRate: 0.9 });
if (!gate.go) {
  console.error("Gate failed:", gate.failures);
  process.exit(1);
}
```

## API

### `new QAClient({ apiKey, baseUrl?, timeoutMs? })`

- `apiKey` — platform-issued Bearer token (required)
- `baseUrl` — defaults to `http://localhost:8765`
- `timeoutMs` — defaults to `10000`

### `qa.trace(opts)`

| Option | Type | Notes |
|---|---|---|
| `userQuery` | string | User's original input (required) |
| `finalAnswer` | string | Agent's final output |
| `spans` | Span[] | Steps. `sequence` is auto-filled by order. |
| `externalId` | string | Idempotency key. Auto-generated if omitted. |
| `sessionId` | string | Multi-turn conversation id. |
| `status` | string | `success` / `failure` / `error`. |
| `model` | string | For cross-model comparison. |
| `totalTokens` / `totalCostUsd` / `durationMs` | number | Cost & latency. |

### `qa.gate({ limit?, minPassRate?, name? })`

Returns `{ go, exit_code, summary, reasons, failures }`. Non-zero `exit_code` = block the merge.

## CI example

```yaml
- name: Agent QA Gate
  env:
    QA_API_KEY: ${{ secrets.QA_API_KEY }}
  run: |
    npx --yes @yunxuan/agent-qa-cli gate --limit 50 --min-pass-rate 0.9
```

(The CLI binary is planned; until then, inline a 5-line Node script.)

## License

MIT
