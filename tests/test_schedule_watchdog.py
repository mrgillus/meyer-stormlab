import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import schedule_watchdog as W  # noqa: E402

NOW = dt.datetime(2026, 12, 3, 12, 0, tzinfo=dt.timezone.utc)


def run(hours_ago, status="completed"):
    return dict(created_at=(NOW - dt.timedelta(hours=hours_ago)).isoformat().replace("+00:00", "Z"), status=status)


def test_dispatch_only_when_stale_and_idle():
    assert W.decide([run(7)], 6.5, NOW)[0] is True
    assert W.decide([run(6)], 6.5, NOW)[0] is False
    assert W.decide([run(0.1, "in_progress"), run(9)], 6.5, NOW)[0] is False
    assert W.decide([], 6.5, NOW)[0] is True
