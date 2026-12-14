"""A run's report: one row per question, then the spec's measured criteria (phase 6 spec,
success criteria 1 to 7)."""

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from tests.assistant_eval.grading import CheckName, Graded, Verdict

# Success criteria 3 and 4 of the phase 6 spec.
FIRST_STEP_P90_MAX_MS = 3000
ANSWER_MAX_MS = 60_000
MEAN_COST_MAX_USD = Decimal("0.10")
PERCENTILE = 90


@dataclass(frozen=True)
class AnswerLog:
    """The fields of the backend's `answer` log line that the report reads (phase 6, T13)."""

    tools: tuple[str, ...]
    rounds: int
    cost_usd: Decimal


@dataclass(frozen=True)
class Summary:
    verdicts: Mapping[CheckName, Counter[Verdict]]
    first_step_p90_ms: int | None
    duration_p90_ms: int | None
    duration_max_ms: int | None
    cost_mean_usd: Decimal | None
    cost_max_usd: Decimal | None
    cost_total_usd: Decimal
    narrated_answers: int
    unlogged: tuple[str, ...]


def summarize(graded: Sequence[Graded], logs: Mapping[str, AnswerLog]) -> Summary:
    verdicts: dict[CheckName, Counter[Verdict]] = {}
    for item in graded:
        for check in item.checks:
            verdicts.setdefault(check.name, Counter())[check.verdict] += 1
    first_steps = [g.measures.first_step_ms for g in graded if g.measures.first_step_ms is not None]
    durations = [g.measures.duration_ms for g in graded if g.measures.duration_ms is not None]
    costs = [logs[g.answer.request_id].cost_usd for g in graded if g.answer.request_id in logs]
    return Summary(
        verdicts=verdicts,
        first_step_p90_ms=percentile(first_steps, PERCENTILE),
        duration_p90_ms=percentile(durations, PERCENTILE),
        duration_max_ms=max(durations, default=None),
        cost_mean_usd=sum(costs, Decimal(0)) / len(costs) if costs else None,
        cost_max_usd=max(costs, default=None),
        cost_total_usd=sum(costs, Decimal(0)),
        narrated_answers=sum(g.measures.narration_chars > 0 for g in graded),
        unlogged=tuple(g.question.question_id for g in graded if g.answer.request_id not in logs),
    )


def percentile(values: Sequence[int], rank: int) -> int | None:
    """The nearest-rank percentile: the smallest value with `rank` % of the values at or
    below it."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[math.ceil(rank / 100 * len(ordered)) - 1]


def markdown(graded: Sequence[Graded], logs: Mapping[str, AnswerLog], summary: Summary) -> str:
    lines = [
        "# Golden run",
        "",
        "| Question | Lang | Kind | Checks | First step ms | Duration ms | Narration | Tools | "
        "Cost USD |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    lines += [_row(item, logs.get(item.answer.request_id)) for item in graded]
    lines += ["", "## Checks", "", "| Check | Ok | Review | Fail |", "|---|---|---|---|"]
    for name, counts in summary.verdicts.items():
        lines.append(
            f"| {name} | {counts[Verdict.OK]} | {counts[Verdict.REVIEW]} | {counts[Verdict.FAIL]} |"
        )
    lines += ["", "## Criteria", "", *_criteria(summary), "", "## Details", ""]
    for item in graded:
        notes = [f"{c.name} {c.verdict}: {c.detail}" for c in item.checks if c.detail]
        lines += [f"- **{item.question.question_id}**: " + ("; ".join(notes) or "no notes")]
    return "\n".join(lines) + "\n"


def _row(item: Graded, log: AnswerLog | None) -> str:
    checks = " ".join(f"{c.name}:{c.verdict}" for c in item.checks if c.verdict is not Verdict.OK)
    measures = item.measures
    cells = [
        item.question.question_id,
        item.question.language,
        item.question.kind,
        checks or "all ok",
        _value(measures.first_step_ms),
        _value(measures.duration_ms),
        str(measures.narration_chars),
        "-" if log is None else f"{' '.join(log.tools)} ({log.rounds} rounds)",
        "-" if log is None else f"{log.cost_usd:.4f}",
    ]
    return "| " + " | ".join(cells) + " |"


def _criteria(summary: Summary) -> list[str]:
    first_step_ok = (
        summary.first_step_p90_ms is not None and summary.first_step_p90_ms <= FIRST_STEP_P90_MAX_MS
    )
    duration_ok = summary.duration_max_ms is not None and summary.duration_max_ms <= ANSWER_MAX_MS
    cost_ok = summary.cost_mean_usd is not None and summary.cost_mean_usd <= MEAN_COST_MAX_USD
    return [
        f"- First step p90: {_value(summary.first_step_p90_ms)} ms "
        f"(at most {FIRST_STEP_P90_MAX_MS}): {_met(first_step_ok)}",
        f"- Duration p90 {_value(summary.duration_p90_ms)} ms, max "
        f"{_value(summary.duration_max_ms)} ms (at most {ANSWER_MAX_MS}): {_met(duration_ok)}",
        f"- Cost mean {_usd(summary.cost_mean_usd)}, max {_usd(summary.cost_max_usd)}, total "
        f"{_usd(summary.cost_total_usd)} (mean at most {MEAN_COST_MAX_USD}): {_met(cost_ok)}",
        f"- Answers that still show narration before a tool call: {summary.narrated_answers}",
        f"- Answers without a log line: {', '.join(summary.unlogged) or 'none'}",
    ]


def _value(value: int | None) -> str:
    return "-" if value is None else str(value)


def _usd(value: Decimal | None) -> str:
    return "-" if value is None else f"{value:.4f} USD"


def _met(ok: bool) -> str:  # noqa: FBT001 - a verdict printed, not a mode switch
    return "met" if ok else "NOT met"
