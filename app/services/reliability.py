"""Pass^k 可靠性评测指标（从主项目移植，零依赖纯函数）。

背景：
  - pass@1 是营销数字，pass^k（同一任务重复跑 k 次全过率）才反映长时程 agent 真实可靠性。

定义：
  - pass@1: 单次通过率
  - pass^k: 同一 case 跑 k 次，k 次全过的概率
  - reliability_score: pass^k / pass@1，< 0.5 说明 flaky
  - flaky_rate: pass@1 > 0 但 pass^k == 0 的 case 占比
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence


@dataclass(frozen=True)
class CaseRunHistory:
    """单个 case 的 k 次重复运行结果。"""
    case_id: str
    successes: list[bool]

    @property
    def k(self) -> int:
        return len(self.successes)

    @property
    def pass_at_1(self) -> float:
        if not self.successes:
            return 0.0
        return sum(self.successes) / len(self.successes)

    @property
    def pass_power_k(self) -> float:
        """k 次全过率（严格全过，不是 pass@k 的组合概率）。"""
        if not self.successes:
            return 0.0
        return 1.0 if all(self.successes) else 0.0


def pass_at_1(history: Sequence[bool]) -> float:
    if not history:
        return 0.0
    return sum(1 for s in history if s) / len(history)


def pass_power_k(history: Sequence[bool]) -> float:
    if not history:
        return 0.0
    return 1.0 if all(history) else 0.0


def reliability_score(history: Sequence[bool]) -> float:
    p1 = pass_at_1(history)
    if p1 == 0.0:
        return 0.0
    return pass_power_k(history) / p1


def is_flaky(history: Sequence[bool], *, min_pass_at_1: float = 0.5) -> bool:
    """pass@1 >= min 但 pass^k == 0 → flaky。"""
    p1 = pass_at_1(history)
    if p1 < min_pass_at_1:
        return False
    return pass_power_k(history) == 0.0


def flaky_rate(histories: Iterable[Sequence[bool]], *, min_pass_at_1: float = 0.5) -> float:
    histories = list(histories)
    if not histories:
        return 0.0
    flaky_count = sum(1 for h in histories if is_flaky(h, min_pass_at_1=min_pass_at_1))
    return flaky_count / len(histories)


@dataclass(frozen=True)
class ReliabilityReport:
    case_count: int
    k_runs: int
    mean_pass_at_1: float
    mean_pass_power_k: float
    flaky_count: int
    flaky_rate: float
    stable_count: int


def evaluate_reliability(histories: dict[str, Sequence[bool]]) -> ReliabilityReport:
    if not histories:
        return ReliabilityReport(
            case_count=0, k_runs=0,
            mean_pass_at_1=0.0, mean_pass_power_k=0.0,
            flaky_count=0, flaky_rate=0.0, stable_count=0,
        )

    k_values = {len(h) for h in histories.values()}
    k_runs = k_values.pop() if len(k_values) == 1 else max(k_values)

    p1_values = [pass_at_1(h) for h in histories.values()]
    pk_values = [pass_power_k(h) for h in histories.values()]

    flaky_count = sum(1 for h in histories.values() if is_flaky(h))
    stable_count = sum(1 for pk in pk_values if pk == 1.0)

    return ReliabilityReport(
        case_count=len(histories),
        k_runs=k_runs,
        mean_pass_at_1=sum(p1_values) / len(p1_values),
        mean_pass_power_k=sum(pk_values) / len(pk_values),
        flaky_count=flaky_count,
        flaky_rate=flaky_count / len(histories),
        stable_count=stable_count,
    )
