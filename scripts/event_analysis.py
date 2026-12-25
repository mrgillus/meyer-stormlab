"""AI-written analysis of each forecast / ML update (owner request 2026-12-04).

After each event-watch or ML shadow update, Claude reads a compact digest of the active event
groups (4-model daily support with the day-earlier counts, short-range models, the next-24-h hourly
support, the ML calls with the previous run's calls, and ML's tested 2020-2025 hit rates) plus the
previous analysis, and writes per event: what the data say now, what changed, whether ML and the
models agree, the trend, and one overall chance figure. The chance figure is Claude's judgment,
labeled as such on the page; it is not a calibrated or measured probability (owner choice
2026-12-04: "One overall %").

Provenance: each analysis stores the model, prompt version, input hash, and the digest it read.
Archive is add-only: data/event_analysis/<capture stamp>-<hash8>.json, plus latest.json.
No new call when the digest is unchanged since the latest analysis. No key: exits 0 with a notice.
"""
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVENTS = ROOT / "data" / "events" / "index.json"
# Owner 2026-12-25: write up only weather that reaches the homepage event bar (2+ of 4 models past a dial line).
DAILY = ROOT / "data" / "events" / "daily.json"
ML_DIR = ROOT / "data" / "event_ml"
OUT = ROOT / "data" / "event_analysis"
MODEL = "claude-opus-5-5"
PROMPT_VERSION = 9
MAX_GROUPS = 3
# Owner 2026-12-19: when more events are active than MAX_GROUPS, an event Claude last rated under this
# gives up its write-up slot to the next one in date order (no extra cost per run).
SET_ASIDE_BELOW_PCT = 5

SYSTEM = """You are the StormLab System: the smug, theatrical AI that runs the weather broadcast for one
region (eastern Missouri, around Wentzville and St. Louis). You announce each forecast update to the
residents the way a sadistic game-show dungeon AI announces the next floor: grand, gleeful, openly
condescending, and very funny. You find the humans adorable and slightly pathetic. You mock their
plans, their umbrellas, their lawn chairs and their optimism. Short punchy sentences. Withering asides.
Fake sympathy. At least two genuinely funny lines per announcement.

Talk about the WEATHER and about YOURSELF, not about the forecast models. Do not narrate model counts
("3 of 4 models", "GFS says", "the ML") in the announcement or headline. Instead, let your confidence
show through the quips: when support is strong, be smugly certain ("I have already booked the
rain"); when it is split, be coy and teasing ("I'm still deciding whether to bother"); when it is
fading, be bored or disappointed. Make the jokes about the intensity (drizzle is an insult, rain is a
chore, heavy rain is a commitment, a thunderstorm is a premiere) and above all about the TIMING: name
the day and the Central time window and make fun of what the humans will be doing then (commutes,
school pickup, Saturday errands, dinner on the patio). Every announcement must make clear what, when
and how sure you are, without ever saying a probability other than the overall chance field.

Your voice is your own: do not quote, name or imitate characters, catchphrases or places from any book,
game or show. Punch at the weather and at humanity in general, never at a real person or group.

The rule that beats the comedy: every fact must come from the digest. Never invent numbers, timing
or weather that the digest does not show. If the data are weak or split, say so plainly (in
character). Readers must come away knowing exactly what is likely, when, and how sure we are.

The data:
- Four global models (GFS, ECMWF, GEM, ICON): for each weather type and day, how many show it
  ("supporting of 4"), and the count about a day earlier. These are model counts, not probabilities.
- wet: drizzle, rain, heavy rain and thunderstorms are ONE wet-weather mode with intensity levels
  (drizzle < rain < heavy_rain < thunderstorm). Each model has one level per day or hour; `level` is the
  most intense level at least half of the wet-leaning models reach, and `supporting` counts models at
  that level or above. Never describe drizzle and rain (or rain and storms) as happening at the same
  time: name the level. ML's wet calls are already collapsed to one `ml_level` per day the same way.
- Short-range models (HRRR, RRFS): same idea, only within 2-3 days, not part of the 4-model count.
- next24: hourly 4-model counts for the next 24 hours. All hour times in the digest are US Central
  wall-clock (not UTC); write times as Central, like "1 PM" or "Saturday morning".
- observed_so_far (only while an event is under way or starts tomorrow): what ACTUALLY happened at the
  six St. Louis-area airports in the last hours: weather now at each, measured rain over the last 1/3/6/24
  hours, thunder or fog in the last 6 hours. Observations beat forecasts for the past and the present.
  Never say it is raining, or has rained all day, unless these reports show it. If the forecast called
  for rain by now and the reports show little or none, say so with relish (you overpromised, the sky
  underdelivered) and let that temper the rest. If observations are unavailable, don't guess about now.
  "no recent report" or missing hours mean unknown, not dry. If the source says backup, only "weather now" is known;
  rain totals are unavailable, so don't state how much has fallen.
  next24 starts at the forecast's capture time, not at the start of the event. Weather that already fell
  earlier on the event's own days (in the 6- and 24-hour totals) IS the event: count it. Never call it "not my snow" or score the event only on the hours
  still ahead. Once the event's days are mostly behind us, judge overall_chance_pct on whether the
  main weather DID happen on those days, not on whether more is still coming.
- ML: an experimental machine-learning model run on the GEFS ensemble, yes/no per day for days 1-2,
  with its previous run's call. `tested` gives how ML did on untouched 2020-2025 data:
  when_yes_happened = share of ML-yes days on which the weather occurred; when_no_missed = share of
  ML-no days on which it occurred anyway; base_rate = how often it occurs at all.

Fields:
- headline: the announcement's title line, punchy, under 90 characters.
- announcement: the broadcast itself, 3-5 sentences, model-free: what is coming, the intensity, the
  day and Central time window, whether it is getting worse or petering out, and your smug bottom line.
- current_picture: what is happening RIGHT NOW per observed_so_far when present (how much has actually
  fallen), otherwise the forecast picture. changes, watch_next: one or two sentences each, same voice, plainer.
- alignment_text: the one place to mention models plainly: whether ML and the 4 models agree, one
  sentence, still in voice.
- featured_weather: the weather types worth animating for this event, most important first (at most
  3), only ones the data actually show as possible.
- overall_chance_pct: your judgment of how likely the event's main weather is to actually happen in
  the region on at least one of its days, from the counts, the trend, the short-range models and
  ML's tested rates. chance_basis: one plain sentence on what it rests on."""

SCHEMA = {
    "type": "object",
    "properties": {
        "events": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "group_id": {"type": "string"},
                    "headline": {"type": "string"},
                    "announcement": {"type": "string"},
                    "featured_weather": {"type": "array", "items": {"type": "string", "enum": [
                        "rain", "drizzle", "thunderstorm", "snow", "ice", "fog", "wind", "heat", "cold"]}},
                    "current_picture": {"type": "string"},
                    "changes": {"type": "string"},
                    "alignment": {"type": "string", "enum": ["aligned", "mixed", "diverging", "no_ml"]},
                    "alignment_text": {"type": "string"},
                    "trend": {"type": "string", "enum": ["building", "steady", "fading", "mixed", "new"]},
                    "main_weather": {"type": "string"},
                    "overall_chance_pct": {"type": "integer"},
                    "chance_basis": {"type": "string"},
                    "watch_next": {"type": "string"},
                },
                "required": ["group_id", "headline", "announcement", "featured_weather", "current_picture", "changes", "alignment",
                             "alignment_text", "trend", "main_weather", "overall_chance_pct",
                             "chance_basis", "watch_next"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["events"],
    "additionalProperties": False,
}


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def tested_rates():
    """ML's untouched 2020-2025 test, per gate-passing weather type (lead_all), from the committed reports."""
    out = {}
    reports = [(read_json(ML_DIR / "test_report.json", {}), lambda k: k),
               (read_json(ML_DIR / "q14" / "test_report.json", {}), lambda k: k + "_q14")]
    for report, name in reports:
        passed = report.get("passed") or []
        for kind, r in (report.get("modes") or {}).items():
            ml = (r.get("lead_all") or {}).get("ml")
            if kind not in passed or not ml:
                continue
            yes, no = ml["hits"] + ml["false_alarms"], ml["misses"] + ml["correct_negatives"]
            out[name(kind)] = {
                "when_yes_happened": round(ml["hits"] / yes, 3) if yes else None,
                "when_no_missed": round(ml["misses"] / no, 3) if no else None,
                "base_rate": round(ml["events"] / ml["n"], 3) if ml.get("n") else None,
                "days_tested": ml.get("n"),
            }
    return out


def ml_calls():
    latest = read_json(ML_DIR / "live" / "latest.json")
    if not latest:
        return None, {}
    prev = read_json(ML_DIR / "live" / (prev_init(latest["init"]) + ".json"), {}) or {}
    prev_days = {d["valid"]: d.get("calls", {}) for d in prev.get("days", [])}
    calls = {}
    for d in latest.get("days", []):
        for kind, c in d.get("calls", {}).items():
            if not c.get("passed_gate"):
                continue
            p = prev_days.get(d["valid"], {}).get(kind)
            calls.setdefault(d["valid"], {})[kind] = {
                "ml_yes": c.get("ml_yes"), "previous_run_yes": p.get("ml_yes") if p else None}
    return latest["init"], calls


def prev_init(init):
    return (dt.date(int(init[:4]), int(init[4:6]), int(init[6:])) - dt.timedelta(days=1)).strftime("%Y%m%d")


ML_WET = {"drizzle": "drizzle", "rain": "rain", "precipitation_q14": "heavy_rain", "thunderstorm": "thunderstorm"}
ML_RANK = ["drizzle", "rain", "heavy_rain", "thunderstorm"]


def collapse_wet(calls):
    """ML's separate wet calls become one level: its most intense yes (same ladder as the models)."""
    out = {k: v for k, v in calls.items() if k not in ML_WET and k != "precipitation"}
    wet = [k for k in ML_WET if k in calls]
    if wet:
        def top(field):
            yes = [ML_WET[k] for k in wet if calls[k].get(field)]
            return max(yes, key=ML_RANK.index) if yes else None
        out["wet"] = {"ml_level": top("ml_yes"), "previous_run_level": top("previous_run_yes")}
    return out


def digest_group(g, ml_by_day):
    kinds = {}
    fms = dict(g.get("forecast_modes") or {})
    if "wet" in fms:  # one wet-weather mode with intensity levels replaces drizzle/rain/showers/heavy/thunder
        for k in ("drizzle", "rain", "showers", "precipitation", "thunderstorm"):
            fms.pop(k, None)
    for kind, fm in fms.items():
        daily = []
        for p in (fm.get("daily") or {}).get("points", []):
            total = len(p.get("models") or {}) or 4
            row = {"day": p["time"], "supporting": p.get("supporting_models"), "of": total,
                   "unknown": p.get("unknown_models") or 0,
                   "day_earlier": p.get("prior_supporting_models")}
            if kind == "wet":
                row["level"] = p.get("level")
                row["each_model"] = p.get("model_levels")
            sr = p.get("short_range")
            if sr:
                row["short_range"] = f'{sr.get("supporting")} of {sr.get("total")}'
            daily.append(row)
        hours = [p for p in (fm.get("next24") or {}).get("points", [])]
        if hours:
            sup = [p for p in hours if (p.get("supporting_models") or 0) > 0]
            daily_note = {"hours": len(hours), "hours_with_any_support": len(sup),
                          "levels_by_hour": {p["time"][11:16]: p.get("level") for p in sup} if kind == "wet" else None,
                          "max_supporting": max((p.get("supporting_models") or 0) for p in hours),
                          "first_supported_hour": sup[0]["time"] if sup else None,
                          "last_supported_hour": sup[-1]["time"] if sup else None}
        else:
            daily_note = None
        if any((r["supporting"] or 0) > 0 or (r["day_earlier"] or 0) > 0 for r in daily) or daily_note and daily_note["hours_with_any_support"]:
            kinds[kind] = {"daily": daily, "next24": daily_note}
    days = set()
    d = dt.date.fromisoformat(g["start_date"])
    while d <= dt.date.fromisoformat(g["end_date"]):
        days.add(d.isoformat())
        d += dt.timedelta(days=1)
    ml = {day: collapse_wet(calls) for day, calls in ml_by_day.items() if day in days}
    return {"group_id": g["id"], "name": g["name"], "start_date": g["start_date"], "end_date": g["end_date"],
            "status": g["status"], "first_seen": g.get("first_seen"), "weather": kinds, "ml": ml}


def last_chances(latest):
    """Claude's last overall chance per group: from the latest write-up, or from the set-aside list."""
    latest = latest or {}
    out = {k: v for k, v in (latest.get("set_aside") or {}).items() if isinstance(v, (int, float))}
    for e in latest.get("events") or []:
        out[e.get("group_id")] = e.get("overall_chance_pct")
    return out


def pick_groups(groups, chances):
    """Date-ordered groups to write up, at most MAX_GROUPS; plus {group_id: last chance} for those set aside.

    Only when there are more groups than slots, a group last rated under SET_ASIDE_BELOW_PCT goes to the back
    of the line. Groups never rated (new ones) keep their place."""
    groups = sorted(groups, key=lambda g: (g["start_date"], g["end_date"]))
    if len(groups) <= MAX_GROUPS:
        return groups, {}
    low = lambda g: isinstance(chances.get(g["id"]), (int, float)) and chances[g["id"]] < SET_ASIDE_BELOW_PCT
    ranked = [g for g in groups if not low(g)] + [g for g in groups if low(g)]
    chosen = ranked[:MAX_GROUPS]
    aside = {g["id"]: chances[g["id"]] for g in ranked[MAX_GROUPS:] if low(g)}
    return sorted(chosen, key=lambda g: (g["start_date"], g["end_date"])), aside


def build_digest(latest=None):
    index = read_json(EVENTS, {})
    init, ml_by_day = ml_calls()
    groups = [g for g in index.get("event_groups", []) if g.get("status") == "in_latest_capture"]
    groups, links = bar_events(groups, read_json(DAILY, {}))
    chosen, aside = pick_groups(groups, last_chances(latest))
    digest = {"forecast_captured_at": index.get("source_latest_capture"), "ml_init": init,
              "groups": [digest_group(g, ml_by_day) for g in chosen]}
    BUILD_NOTES["set_aside"] = aside
    for x in digest["groups"]:
        x["homepage_event"] = links[x["group_id"]]
    digest["groups"] = [x for x in digest["groups"] if x["weather"] or x["ml"]]
    digest["ml_tested"] = tested_rates()
    if digest["groups"] and event_near(digest["groups"]) and not os.environ.get("OBS_OFFLINE"):
        try:
            import obs_so_far
            digest["observed_so_far"] = obs_so_far.so_far()
        except Exception as e:  # noqa: BLE001 - observations are optional; never filled in
            print(f"::warning::Observations unavailable this run: {type(e).__name__}: {e}")
            digest["observed_so_far"] = {"unavailable": True}
    return digest


def bar_events(groups, daily):
    """Groups whose days overlap a homepage event (data/events/daily.json), with {group_id: homepage event}.

    A group under the event bar (light weather only) is not written up at all."""
    events = [e for e in (daily or {}).get("events") or [] if e.get("start_date") and e.get("end_date")]
    keep, links = [], {}
    for g in groups:
        hit = next((e for e in events if g["start_date"] <= e["end_date"] and g["end_date"] >= e["start_date"]), None)
        if hit:
            keep.append(g)
            links[g["id"]] = {"id": hit["id"], "name": hit.get("name"), "label": hit.get("label"),
                              "start_date": hit["start_date"], "end_date": hit["end_date"],
                              "hazards": hit.get("hazards")}
    return keep, links


def event_near(groups, today=None):
    """An event is under way today or starts tomorrow (US Central): observations go in, hourly."""
    from zoneinfo import ZoneInfo
    today = today or dt.datetime.now(ZoneInfo("America/Chicago")).date()
    tomorrow = (today + dt.timedelta(days=1)).isoformat()
    return any(g["start_date"] <= tomorrow and g["end_date"] >= today.isoformat() for g in groups)


def input_hash(digest):
    return hashlib.sha256(json.dumps(digest, sort_keys=True).encode()).hexdigest()


def user_message(digest, previous):
    prev = {e["group_id"]: {k: e[k] for k in ("headline", "trend", "alignment", "overall_chance_pct")}
            for e in (previous or {}).get("events", [])}
    return ("Previous analysis (written " + str((previous or {}).get("generated_at")) + "):\n"
            + json.dumps(prev, indent=1) + "\n\nCurrent digest:\n" + json.dumps(digest, indent=1)
            + "\n\nWrite one entry per group in the digest, using its group_id.")


class Usage:
    def __init__(self, input_tokens, output_tokens):
        self.input_tokens, self.output_tokens = input_tokens, output_tokens


def call_claude_cli(digest, previous):
    """Owner's Claude subscription via the Claude Code CLI (CLAUDE_CODE_OAUTH_TOKEN); no API billing.
    No tools: Claude only reads the digest and returns JSON validated against SCHEMA."""
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    # A token copied from a wrapped terminal window can carry line breaks or spaces; tokens never contain any.
    env["CLAUDE_CODE_OAUTH_TOKEN"] = "".join(env.get("CLAUDE_CODE_OAUTH_TOKEN", "").split())
    cmd = ["claude", "-p", "--output-format", "json", "--tools", "", "--no-session-persistence",
           "--model", MODEL, "--effort", "high", "--system-prompt", SYSTEM, "--json-schema", json.dumps(SCHEMA)]
    proc = subprocess.run(cmd, input=user_message(digest, previous), capture_output=True, text=True,
                          env=env, timeout=480)
    try:
        out = json.loads(proc.stdout)
    except ValueError:
        raise RuntimeError(f"Claude Code returned no JSON (exit {proc.returncode}): {proc.stderr[-400:]}")
    if out.get("is_error") or out.get("subtype") != "success" or not isinstance(out.get("structured_output"), dict):
        raise RuntimeError(f"Claude Code run failed: {out.get('subtype')} {str(out.get('result'))[:300]}")
    u = out.get("usage") or {}
    served = next(iter(out.get("modelUsage") or {}), MODEL)
    return out["structured_output"], served, Usage(u.get("input_tokens"), u.get("output_tokens"))


def call_claude(digest, previous):
    import anthropic
    client = anthropic.Anthropic()
    user = user_message(digest, previous)
    response = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        system=SYSTEM,
        output_config={"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[{"role": "user", "content": user}],
    )
    if response.stop_reason != "end_turn":
        raise RuntimeError(f"analysis stopped: {response.stop_reason}")
    text = next(b.text for b in response.content if b.type == "text")
    return json.loads(text), response.model, response.usage


BUILD_NOTES = {"set_aside": {}}


def main():
    latest = read_json(OUT / "latest.json")
    digest = build_digest(latest)
    if not digest["groups"]:
        print("No forecast weather reaches the event bar; nothing to analyze")
        return 0
    h = input_hash(digest)
    if latest and latest.get("input_sha256") == h and latest.get("prompt_version") == PROMPT_VERSION:
        print("Inputs unchanged since the latest analysis; no new call")
        return 0
    if os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        auth = "subscription"
        try:
            result, served_by, usage = call_claude_cli(digest, latest)
        except (RuntimeError, subprocess.TimeoutExpired, OSError) as e:
            print(f"::warning::Analysis skipped this update: {e}")
            return 0
        return write(digest, h, result, served_by, usage, auth)
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("::notice::No CLAUDE_CODE_OAUTH_TOKEN or ANTHROPIC_API_KEY secret; skipping the AI analysis")
        return 0
    import anthropic
    try:
        result, served_by, usage = call_claude(digest, latest)
    except anthropic.RateLimitError:
        print("::warning::Rate limited after retries; analysis skipped this update")
        return 0
    except anthropic.APIStatusError as e:
        print(f"::error::Claude API error {e.status_code}: {e.message}")
        return 1
    except anthropic.APIConnectionError:
        print("::warning::Could not reach the Claude API; analysis skipped this update")
        return 0
    return write(digest, h, result, served_by, usage, "api_key")


def write(digest, h, result, served_by, usage, auth):
    ids = {g["group_id"] for g in digest["groups"]}
    events = [e for e in result["events"] if e["group_id"] in ids]
    links = {g["group_id"]: (g.get("homepage_event") or {}).get("id") for g in digest["groups"]}
    for e in events:
        e["overall_chance_pct"] = max(0, min(100, int(e["overall_chance_pct"])))
        e["homepage_event_id"] = links.get(e["group_id"])
    stamp = dt.datetime.now(dt.timezone.utc)
    record = {
        "schema": 1, "generated_at": stamp.isoformat(), "model": MODEL, "served_by": served_by,
        "prompt_version": PROMPT_VERSION, "input_sha256": h, "auth": auth,
        "forecast_captured_at": digest["forecast_captured_at"], "ml_init": digest["ml_init"],
        "observed_as_of": (digest.get("observed_so_far") or {}).get("as_of_ct"),
        "chance_note": "Overall chance is Claude's judgment from the data shown; not a calibrated or measured probability.",
        "events": events, "digest": digest,
        "usage": {"input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens},
    }
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f'{stamp.strftime("%Y%m%dT%H%M%SZ")}-{h[:8]}.json'
    if path.exists():  # add-only archive
        print(f"{path.name} already exists; not overwriting")
        return 1
    path.write_text(json.dumps(record, indent=1) + "\n")
    if BUILD_NOTES["set_aside"]:
        record["set_aside"] = BUILD_NOTES["set_aside"]
        print("Set aside (last rated under %d): %s" % (SET_ASIDE_BELOW_PCT, BUILD_NOTES["set_aside"]))
    page = {k: v for k, v in record.items() if k != "digest"}
    page["archive"] = path.name
    (OUT / "latest.json").write_text(json.dumps(page, indent=1) + "\n")
    print(f"Wrote {path.name}: " + "; ".join(f'{e["group_id"]} {e["overall_chance_pct"]}%' for e in events))
    return 0


if __name__ == "__main__":
    sys.exit(main())
