"""Self-check for compute_stats: two overlapping tasks sum into stepwise periods."""

from datetime import UTC, datetime

from scripts.evaluation.resource_stats import _avg_max, _pretty, compute_stats


def _ts(s: str) -> str:
    return datetime.fromisoformat(s).astimezone(UTC).isoformat()


def _node(start: str, end: str, **stats) -> dict:
    return {
        "workflowLevel": {"value": "task"},
        "start": {"value": _ts(start)},
        "complete": {"value": _ts(end)},
        **{k: {"value": v} for k, v in stats.items()},
    }


def test_compute_stats() -> None:
    data = {
        "workflowLevel": {"value": "session"},
        "hasPart": [
            _node("2026-01-01T00:00:00+00:00", "2026-01-01T00:10:00+00:00", **{"%cpu": 100, "cpus": 2}),
            _node("2026-01-01T00:05:00+00:00", "2026-01-01T00:15:00+00:00", **{"%cpu": 50, "cpus": 1}),
        ],
    }
    periods = compute_stats([data], ["%cpu", "cpus"])
    assert [(p["%cpu"], p["cpus"]) for p in periods] == [
        (100.0, 2.0),   # t0-5: only task A
        (150.0, 3.0),   # t5-10: A + B overlap
        (50.0, 1.0),    # t10-15: only task B
    ]
    assert [p["start"].isoformat() for p in periods] == [
        "2026-01-01T00:00:00+00:00",
        "2026-01-01T00:05:00+00:00",
        "2026-01-01T00:10:00+00:00",
    ]


def test_pretty() -> None:
    period = {
        "start": datetime.fromisoformat("2026-01-01T00:00:00.123456+00:00"),
        "end": datetime.fromisoformat("2026-01-01T00:05:00+00:00"),
        "%cpu": 250.0,
        "memory": 2_000_000_000,
        "rss": 1_000_000_000,
    }
    out = _pretty(period, ["%cpu", "memory", "rss"])
    assert out["start"] == "01.01.2026 00:00:00.123456"
    assert out["cpu_utilization"] == 2.5
    assert out["memory"] == "2.000000000"
    assert out["rss"] == "1.000000000"
    assert "%cpu" not in out


def test_avg_max() -> None:
    data = {
        "workflowLevel": {"value": "session"},
        "hasPart": [
            _node("2026-01-01T00:00:00+00:00", "2026-01-01T00:10:00+00:00", **{"%cpu": 100}),
            _node("2026-01-01T00:05:00+00:00", "2026-01-01T00:15:00+00:00", **{"%cpu": 50}),
        ],
    }
    periods = compute_stats([data], ["%cpu"])
    # durations 5m/5m/5m, scaled vals 1.0/1.5/0.5 -> avg (1+1.5+0.5)/3 = 1.0
    avg, mx = _avg_max(periods, "%cpu")
    assert avg == 1.0
    assert mx == 1.5


if __name__ == "__main__":
    test_compute_stats()
    test_pretty()
    test_avg_max()
    print("ok")