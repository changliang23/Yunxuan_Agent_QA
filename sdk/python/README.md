# yunxuan-qa

Yunxuan Agent QA 官方 Python 接入包。**零依赖**（只用标准库），三行代码把你的 Agent 执行轨迹上报到 QA 平台。

## 安装

```bash
pip install yunxuan-qa
```

## 三行接入

```python
from yunxuan_qa import QAClient

qa = QAClient(api_key="sk-你的key", base_url="https://qa.yunxuan.net.cn")

qa.trace(
    user_query="北京明天天气怎么样",
    final_answer="北京明天晴，25℃",
    spans=[
        {"span_type": "tool", "name": "weather", "input": {"city": "北京"}, "output": {"temp": 25}},
    ],
    model="gpt-4",
    duration_ms=1200,
)
```

## 跑上线门禁

```python
report = qa.gate(limit=50, min_pass_rate=0.9)
if report["go"]:
    print("✅ 可以发布")
else:
    print("🚫 拦截发布：", report["reasons"])
```

## spans 字段

| 字段 | 说明 |
|---|---|
| `span_type` | `llm` / `tool` / `thought` / `action` |
| `name` | 工具名或模型名 |
| `input` / `output` | dict |
| `latency_ms` / `tokens` | 可选 |
| `error` | 报错信息（有则算工具失败） |

## 为什么零依赖

不把 httpx/requests 强加给你的项目——QA 上报是旁路，不该拖慢你的主依赖。出问题也只是上报失败，不影响你的 Agent 运行。
