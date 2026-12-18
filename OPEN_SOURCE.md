# 开源边界说明

本项目采用 **开源核心 + 付费云** 模式。开源部分攒 GitHub 星做获客，付费部分是闭环。

## 开源（MIT，自由使用/自部署）

| 模块 | 路径 | 说明 |
|---|---|---|
| Golden Case 管理 | `app/api/v1/golden.py` | 定义"什么叫做对了" |
| Bad case 回流 | `app/api/v1/badcases.py` | 失败 trace → 人工 review → 校准 golden |
| 轨迹分析 | `app/services/trajectory.py` | 7 类问题自动诊断 |
| 硬规则评测 | `app/services/evaluator.py` | 状态/工具/关键词确定性判定 |
| 接入 SDK | `sdk/python/` | 三行代码上报 trace |
| 单机版门禁 | `POST /evaluations/gate` | 指定 trace_ids 跑 CI 门禁 |

**你可以**：自己部署、自己接 Agent、自己定义 golden、跑开源门禁。完全免费。

## 付费云（¥99-299/月）

| 能力 | 为什么收钱 |
|---|---|
| 一键门禁 `gate/run` | 自动拉最近 trace + LLM judge 双通判 |
| 飞书/企微告警 | fail 自动推群拦发布 |
| 运行时质量监控 | 质量趋势 + 幻觉/拒答诊断 + 漂移告警 |
| Langfuse 导入 | 零迁移成本 |
| 行业模板库 | AI 客服 50 例开箱即用 |
| 定时回归 | cron 自动跑 |

## 为什么这样分

Langfuse/promptfoo 已经把"可观测"和"离线评测"做透了。我们开源的是**测试老兵的方法论**（golden 管理 + bad case 回流 + 轨迹诊断），付费的是**"上线别翻车 + 线上别漂移"的闭环**——这才是小团队愿意每月付钱的东西。

开源版攒星，付费版收钱。不做企业版（SSO/RBAC/等保），那不是我们的市场。
