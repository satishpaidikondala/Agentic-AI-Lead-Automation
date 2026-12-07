"""Evaluation metrics calculation: confusion matrix, precision/recall, extraction, routing, dedup."""

from __future__ import annotations

from dataclasses import dataclass
from statistics import mean
from typing import Any


LABELS = ["Hot", "Warm", "Cold"]


@dataclass
class CaseOutcome:
    """Recorded execution outcome for a single evaluation lead."""

    case_id: str
    category: str
    expected_score: str
    predicted_score: str
    expected_routing: str
    predicted_routing: str
    field_hits: int
    field_total: int
    duplicate_correct: bool
    latency_ms: float
    cost_usd: float
    lead_id: str
    notes: str = ""


def compute_confusion_matrix(outcomes: list[CaseOutcome]) -> dict[str, dict[str, int]]:
    """Return 3x3 confusion matrix {actual: {predicted: count}}."""
    matrix: dict[str, dict[str, int]] = {
        actual: {pred: 0 for pred in LABELS} for actual in LABELS
    }
    for o in outcomes:
        if o.expected_score in matrix and o.predicted_score in matrix[o.expected_score]:
            matrix[o.expected_score][o.predicted_score] += 1
    return matrix


def compute_per_class_metrics(matrix: dict[str, dict[str, int]]) -> dict[str, dict[str, float]]:
    """Calculate precision, recall, and F1 per Hot/Warm/Cold class."""
    metrics: dict[str, dict[str, float]] = {}
    for cls in LABELS:
        tp = matrix[cls][cls]
        fp = sum(matrix[other][cls] for other in LABELS if other != cls)
        fn = sum(matrix[cls][other] for other in LABELS if other != cls)
        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
        metrics[cls] = {
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
            "support": tp + fn,
        }
    return metrics


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = int(round((pct / 100.0) * (len(ordered) - 1)))
    return round(ordered[idx], 2)


def summarize_variant(variant_name: str, outcomes: list[CaseOutcome]) -> dict[str, Any]:
    """Aggregate all mandatory evaluation metrics for one prompt/model variant."""
    scored_outcomes = [o for o in outcomes if o.predicted_routing != "opt_out_blocked"]
    score_correct = sum(1 for o in scored_outcomes if o.expected_score == o.predicted_score)
    score_accuracy = round(score_correct / len(scored_outcomes), 4) if scored_outcomes else 0.0

    matrix = compute_confusion_matrix(scored_outcomes)
    per_class = compute_per_class_metrics(matrix)

    routing_correct = sum(1 for o in outcomes if o.expected_routing == o.predicted_routing)
    routing_accuracy = round(routing_correct / len(outcomes), 4) if outcomes else 0.0

    total_fields = sum(o.field_total for o in outcomes)
    hit_fields = sum(o.field_hits for o in outcomes)
    field_accuracy = round(hit_fields / total_fields, 4) if total_fields > 0 else 0.0

    dup_cases = [o for o in outcomes if o.category == "duplicates_repeats"]
    dup_correct = sum(1 for o in dup_cases if o.duplicate_correct)
    dup_accuracy = round(dup_correct / len(dup_cases), 4) if dup_cases else 1.0

    latencies = [o.latency_ms for o in outcomes if o.latency_ms > 0]
    costs = [o.cost_usd for o in outcomes]

    misclassified = [
        {
            "case_id": o.case_id,
            "category": o.category,
            "expected_score": o.expected_score,
            "predicted_score": o.predicted_score,
            "expected_routing": o.expected_routing,
            "predicted_routing": o.predicted_routing,
            "notes": o.notes,
        }
        for o in outcomes
        if (o.predicted_routing != "opt_out_blocked" and o.expected_score != o.predicted_score)
        or (o.expected_routing != o.predicted_routing)
        or (not o.duplicate_correct)
    ]

    return {
        "variant": variant_name,
        "total_cases": len(outcomes),
        "score_accuracy": score_accuracy,
        "hot_lead_recall": per_class["Hot"]["recall"],
        "confusion_matrix": matrix,
        "per_class_metrics": per_class,
        "field_extraction_accuracy": field_accuracy,
        "routing_accuracy": routing_accuracy,
        "duplicate_handling_accuracy": dup_accuracy,
        "mean_latency_ms": round(mean(latencies), 2) if latencies else 0.0,
        "p50_latency_ms": percentile(latencies, 50),
        "p95_latency_ms": percentile(latencies, 95),
        "mean_cost_per_lead_usd": round(mean(costs), 6) if costs else 0.0,
        "total_cost_usd": round(sum(costs), 6),
        "misclassified_or_mishandled": misclassified,
    }
