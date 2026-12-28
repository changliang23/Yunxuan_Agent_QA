"""Bradley-Terry relative win-rate (P1-5).

Absolute scores (Fisher's test) cannot answer "how much better is B than A".
The Bradley-Terry model estimates an implicit strength theta per version from
pairwise results; P(A beats B) = sigmoid(theta_A - theta_B).

MVP: iterative MLE (classic Bradley-Terry 1952) without scipy.
Input is a list of (winner, loser) pairs; ties passed as (a, a) are ignored.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass


@dataclass
class BTResult:
    strength: dict[str, float]          # theta per version
    win_rate: dict[str, float]          # empirical win rate
    pair_count: int


def estimate_bradley_terry(
    matches: list[tuple[str, str]],
    iterations: int = 50,
    tol: float = 1e-6,
) -> BTResult:
    """Estimate BT strengths from pairwise match results."""
    players = set()
    wins: dict[str, int] = defaultdict(int)
    matches_played: dict[str, int] = defaultdict(int)
    paired = []
    for w, l in matches:
        if w == l:
            continue  # tie
        players.add(w)
        players.add(l)
        wins[w] += 1
        matches_played[w] += 1
        matches_played[l] += 1
        paired.append((w, l))

    if not players:
        return BTResult(strength={}, win_rate={}, pair_count=0)

    theta = {p: 0.0 for p in players}

    for _ in range(iterations):
        delta = 0.0
        for p in players:
            denom_sum = 0.0
            opp_games: dict[str, int] = defaultdict(int)
            for w, l in paired:
                if w == p:
                    opp_games[l] += 1
                elif l == p:
                    opp_games[w] += 1
            for opp, games in opp_games.items():
                denom_sum += games / (math.exp(theta[p]) + math.exp(theta[opp]))
            new_theta = math.log(max(wins[p], 0.5) / max(denom_sum, 1e-9))
            delta = max(delta, abs(new_theta - theta[p]))
            theta[p] = new_theta
        if delta < tol:
            break

    # Normalize so the first player's theta = 0
    base = theta[next(iter(players))]
    theta = {p: round(v - base, 4) for p, v in theta.items()}

    win_rate = {
        p: round(wins[p] / max(matches_played[p], 1), 3) for p in players
    }

    return BTResult(strength=theta, win_rate=win_rate, pair_count=len(paired))


def predict_win_prob(strength: dict[str, float], a: str, b: str) -> float:
    """Given theta, predict P(A beats B) = sigmoid(theta_A - theta_B)."""
    ta = strength.get(a, 0.0)
    tb = strength.get(b, 0.0)
    return round(1.0 / (1.0 + math.exp(tb - ta)), 3)
