"""Research-only dual output; weighted inches are a signal, not probability."""
import math

def dual_output(accumulation, weighted):
    a, w = float(accumulation), float(weighted)
    if not all(math.isfinite(x) and x >= 0 for x in (a, w)):
        raise ValueError("Invalid snowfall prediction")
    return {"expected_accumulation_in": a, "heavy_signal_in": w,
            "heavy_signal_ge4": w >= 4.0}

def summarize(rows):
    """Evaluate fixed heads on identical held-out station-event rows."""
    if not rows:
        raise ValueError("No held-out predictions")
    storms = {}
    for row in rows:
        p = dual_output(row["combined"], row["weighted"])
        y = float(row["observed_in"])
        if not math.isfinite(y) or y < 0:
            raise ValueError("Invalid observation")
        s = storms.setdefault(row["storm"], {"errors": [], "observed": False,
                                              "signal": False})
        s["errors"].append(abs(p["expected_accumulation_in"] - y))
        s["observed"] |= y >= 4
        s["signal"] |= p["heavy_signal_ge4"]
    hits = sum(s["observed"] and s["signal"] for s in storms.values())
    misses = sum(s["observed"] and not s["signal"] for s in storms.values())
    false = sum(not s["observed"] and s["signal"] for s in storms.values())
    denom = hits + misses + false
    return {"station_events": len(rows), "storms": len(storms),
            "storm_weighted_mae_in": sum(sum(s["errors"])/len(s["errors"]) for s in storms.values())/len(storms),
            "hits": hits, "misses": misses, "false_alarms": false,
            "csi": hits/denom if denom else None,
            "research_only": True, "prospective": False}
