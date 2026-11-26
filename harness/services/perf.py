from collections import defaultdict
from typing import Literal

from contracts import PerfRow, Span
from harness.ports import Repo


def percentile(values: list[int], fraction: float) -> float:
    at = (len(values) - 1) * fraction
    i = int(at)
    return round(values[i] + (values[min(i + 1, len(values) - 1)] - values[i]) * (at - i), 1)


async def performance(repo: Repo, group: Literal["agent", "action", "scenario"]) -> list[PerfRow]:
    latest: dict[str, tuple[Span, str]] = {}
    for ev in await repo.events():
        for data in ([ev.data["span"]] if ev.data.get("span") else []) + ev.data.get("steps", []):
            span = Span.model_validate(data)
            latest[span.id] = (span, ev.run_id)
    groups: dict[str, list[tuple[int, bool, str]]] = defaultdict(list)
    for span, run_id in latest.values():
        if (
            span.kind not in ("step", "tool", "model")
            or span.ended_at is None
            or span.status not in ("ok", "error")
        ):
            continue
        label = {
            "agent": span.data.get("agent_id"),
            "action": span.data.get("action", span.label),
            "scenario": span.data.get("scenario"),
        }[group]
        if label:
            groups[str(label)].append(
                (max(0, span.ended_at - span.started_at), span.status == "error", run_id)
            )
    return [
        PerfRow(
            group=k,
            count=len(v),
            failure_rate=sum(x[1] for x in v) / len(v),
            p50=percentile(times, 0.5),
            p90=percentile(times, 0.9),
            p99=percentile(times, 0.99),
            runs=list(dict.fromkeys(x[2] for x in v)),
        )
        for k, v in sorted(groups.items())
        if (times := sorted(x[0] for x in v))
    ]
