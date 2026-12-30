"""Auto-cluster pending badcases for triage (P1-1).

Groups loose badcases by their "root failure mechanism" so triage reviews one
cluster at a time instead of row-by-row. MVP does not depend on embeddings
(avoids pulling in a vector model): it buckets by normalized causal_mechanism text.
When ARK multimodal embeddings are wired in later, swap _cluster_key for a vector
bucket -- the interface stays the same.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy.orm import Session

from app.models import BadCase, BadCaseCluster

logger = logging.getLogger(__name__)


def _normalize(text: str | None) -> str:
    if not text:
        return ""
    t = text.lower().strip()
    t = re.sub(r"[^\w\s]+", " ", t)  # strip punctuation
    t = re.sub(r"\s+", " ", t).strip()
    return t[:80]


def _cluster_key(bc: BadCase) -> str:
    """Cluster key: causal_mechanism first, failure_reason as fallback."""
    key = _normalize(bc.causal_mechanism)
    if not key:
        key = _normalize(bc.failure_reason)
    if not key:
        return "uncategorized"
    return key


def cluster_pending_badcases(db: Session, tenant_id: int) -> list[dict[str, Any]]:
    """Cluster the tenant's pending badcases, persist buckets, return clusters (size desc)."""
    pending = (
        db.query(BadCase)
        .filter(BadCase.tenant_id == tenant_id, BadCase.status == "pending")
        .all()
    )
    if not pending:
        return []

    buckets: dict[str, list[BadCase]] = {}
    for bc in pending:
        k = _cluster_key(bc)
        buckets.setdefault(k, []).append(bc)

    clusters_out: list[dict[str, Any]] = []
    for key, members in buckets.items():
        size = len(members)
        ids = [m.id for m in members]
        label_src = members[0].causal_mechanism or members[0].failure_reason or members[0].user_query
        label = (label_src or "")[:120]

        existing = (
            db.query(BadCaseCluster)
            .filter(BadCaseCluster.tenant_id == tenant_id, BadCaseCluster.cluster_key == key)
            .first()
        )
        if existing:
            existing.size = size
            existing.badcase_ids = ids
            existing.label = label
            existing.causal_mechanism = members[0].causal_mechanism
            cluster_id = existing.id
        else:
            c = BadCaseCluster(
                tenant_id=tenant_id,
                cluster_key=key,
                label=label,
                causal_mechanism=members[0].causal_mechanism,
                size=size,
                badcase_ids=ids,
            )
            db.add(c)
            db.flush()
            cluster_id = c.id

        clusters_out.append({
            "cluster_id": cluster_id,
            "cluster_key": key,
            "label": label,
            "size": size,
            "badcase_ids": ids,
            "sample_queries": [m.user_query[:60] for m in members[:3]],
        })

    db.commit()
    clusters_out.sort(key=lambda c: c["size"], reverse=True)
    return clusters_out
