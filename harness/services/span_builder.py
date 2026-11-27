from datetime import datetime

from contracts import CaseSnapshot, Span

from .common import ident


def millis(value: str | datetime) -> int:
    return int((datetime.fromisoformat(value) if isinstance(value, str) else value).timestamp() * 1000)


def clock_offset(starts: list[int], ends: list[int], anchor: Span | None) -> int:
    """Shift cloud step times into the locally observed tool window; 0 when they already fit or no window."""
    if not starts or anchor is None or anchor.ended_at is None:
        return 0
    first, last = min(starts), max(ends)
    if first >= anchor.started_at and last <= anchor.ended_at:
        return 0
    if last - first > anchor.ended_at - anchor.started_at:
        return anchor.started_at - first
    return anchor.ended_at - last


def case_spans(
    snapshot: CaseSnapshot,
    root: str,
    anchor: Span | None,
    placeholder: Span | None,
    inferred: bool,
    fallback: int,
) -> tuple[Span, list[Span]]:
    ends = [millis(step.timestamp) for step in snapshot.trace]
    starts = [end - round(step.latency_ms) for step, end in zip(snapshot.trace, ends)]
    offset = clock_offset(starts, ends, anchor)
    ends = [end + offset for end in ends]
    starts = [start + offset for start in starts]
    case = Span(
        id=placeholder.id if placeholder else ident("sp"),
        parent_span_id=anchor.id if anchor else root,
        kind="case",
        label=snapshot.case_id,
        relation="inferred" if inferred or not anchor else "observed",
        started_at=anchor.started_at if anchor else (starts[0] if starts else fallback),
        ended_at=(anchor.ended_at if anchor else None) or (ends[-1] if ends else fallback),
        status="ok",
        data={
            "case_id": snapshot.case_id,
            "scenario": snapshot.scenario,
            "budget": snapshot.budget,
            "clock_offset_ms": offset,
        },
    )
    steps = [
        Span(
            id=ident("sp"),
            parent_span_id=case.id,
            kind="step",
            label=step.action,
            started_at=start,
            ended_at=end,
            status="ok" if step.success else "error",
            data={
                **step.details,
                "step": step.step,
                "action": step.action,
                "agent_id": step.agent_id,
                "scenario": snapshot.scenario,
                "reason": step.reason,
                "priority": step.priority,
                "success": step.success,
                "summary": step.summary,
                "clock_offset_ms": offset,
            },
        )
        for step, start, end in zip(snapshot.trace, starts, ends)
    ]
    return case, steps
