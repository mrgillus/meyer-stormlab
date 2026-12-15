"""Capture real daily station reports and link them to forecast-event case files.

RCC-ACIS snowfall/precipitation are STATION OBSERVATIONS, but their daily
report dates are NOT necessarily midnight-to-midnight forecast windows.
Daily (single-day) forecast errors are therefore never computed. Snow and
liquid-precipitation events are scored only as clock-independent event
totals (scripts/event_totals.py), which bound the effect of any station
observation clock instead of assuming one.
"""
from __future__ import annotations
import datetime as dt
import json
import math
import pathlib
import time
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo
try:
    import event_totals
except ImportError:  # imported as scripts.event_verification (tests)
    from scripts import event_totals

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
EVENTS = DATA / "events"
OUT = DATA / "verification"
SOURCE = "https://data.rcc-acis.org/MultiStnData"
TZ = ZoneInfo("America/Chicago")
UTC = dt.timezone.utc
BBOX = (-91.35, 38.25, -89.75, 39.2)
TOWNS = {
    "Wentzville": (38.8114, -90.8529),
    "St. Louis": (38.6270, -90.1994),
    "St. Charles": (38.7881, -90.4974),
    "Affton": (38.5581, -90.3366),
    "Wildwood": (38.5920, -90.5587),
    "Washington": (38.5581, -91.0121),
    "Belleville": (38.5201, -89.9839),
    "Alton": (38.8906, -90.1843),
}
MAX_DISTANCE_MI = 20.0
MAX_CASE_DAYS = 30
MAX_STATIONS = 1000
MAX_REPORTS = 20000

def load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default

def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(obj, indent=2, allow_nan=False) + "\n"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(body, encoding="utf-8")
    tmp.replace(path)

def parseday(s):
    return dt.date.fromisoformat(s)

def parseutc(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(UTC)

def distance_miles(a, b):
    lat1, lon1 = a
    lat2, lon2 = b
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dp = phi2 - phi1
    dl = math.radians(lon2 - lon1)
    h = math.sin(dp/2)**2 + math.cos(phi1)*math.cos(phi2)*math.sin(dl/2)**2
    return 3958.7613 * 2 * math.atan2(math.sqrt(h), math.sqrt(max(0., 1-h)))

def decode_amount(raw):
    """Return a finite measurement or a qualifying reason to exclude it.

    Trace, accumulated/multiday, missing, and flagged records are never
    converted to measured zero. ACIS add=t,f arrays are preserved.
    """
    value = raw
    clock = None
    flags = None
    if isinstance(raw, (list, tuple)):
        if not raw:
            return (None, "missing", None, None)
        value = raw[0]
        clock = str(raw[1]).strip() if len(raw)>1 and raw[1] is not None else None
        flags = str(raw[2]).strip() if len(raw)>2 and raw[2] is not None else None
    if value is None or isinstance(value, bool):
        return (None, "missing", clock, flags)
    if isinstance(value, str):
        token = value.strip().upper()
        if token in ("", "M", "NA", "NULL", "-"):
            return (None, "missing", clock, flags)
        if token == "T":
            return (None, "trace", clock, flags)
        if token.endswith("A"):
            return (None, "accumulated_interval_unknown", clock, flags)
    if flags and flags.upper() not in ("", "-"):
        return (None, "flagged", clock, flags)
    try:
        amount = float(value)
    except (ValueError, TypeError):
        return (None, "unrecognized", clock, flags)
    if not math.isfinite(amount) or amount < 0 or amount > 80:
        return (None, "out_of_range", clock, flags)
    return (round(amount, 3), "measured", clock, flags)

def provider_params(start, end):
    return {
        "bbox": ",".join(str(x) for x in BBOX),
        "sdate": start.isoformat(), "edate": end.isoformat(),
        "meta": "name,state,ll,sids,uid",
        "elems": [
            {"name":"snow", "interval":"dly", "duration":"dly", "add":"t,f"},
            {"name":"pcpn", "interval":"dly", "duration":"dly", "add":"t,f"},
        ],
        "output":"json",
    }

def provider_request(start, end):
    """Readable diagnostic URL; production sends the complex JSON as POST."""
    params=provider_params(start,end)
    params["elems"]=json.dumps(params["elems"],separators=(",",":"))
    return SOURCE+"?"+urllib.parse.urlencode(params)

def fetch_observations(start,end):
    params=provider_params(start,end)
    encoded=urllib.parse.urlencode({"params":json.dumps(params,separators=(",",":"))}).encode("utf-8")
    last=None
    for attempt in range(3):
        try:
            req=urllib.request.Request(SOURCE,data=encoded,
                headers={"User-Agent":"MeyerStormLab/1.0 (regional climate verification)",
                         "Accept":"application/json",
                         "Content-Type":"application/x-www-form-urlencoded; charset=UTF-8"})
            with urllib.request.urlopen(req,timeout=45) as res:
                result=json.load(res)
            if not isinstance(result,dict) or "error" in result or not isinstance(result.get("data"),list):
                raise ValueError("ACIS response error: "+str(result.get("error") if isinstance(result,dict) else "invalid structure")[:240])
            return result,SOURCE
        except urllib.error.HTTPError as exc:
            detail=exc.read(300).decode("utf-8",errors="replace")
            last=f"HTTP {exc.code}: {detail}"
            if exc.code<500 and exc.code!=429:break
        except (urllib.error.URLError,TimeoutError,ValueError,OSError) as exc:
            last=exc
        if attempt<2:time.sleep(2*(attempt+1))
    raise RuntimeError("RCC-ACIS unavailable or did not return a valid response: "+str(last))

def normalize_provider(raw,start,end):
    stations = []
    observations = []
    seen = set()
    for entry in raw.get("data",[])[:MAX_STATIONS]:
        if not isinstance(entry,dict):continue
        meta=entry.get("meta") or {}
        ll=meta.get("ll")
        if not isinstance(ll,(list,tuple)) or len(ll)!=2:continue
        try:
            lon,lat=map(float,ll)
        except (TypeError,ValueError):continue
        if not (-92<lon<-89 and 37.5<lat<40):continue
        uid=meta.get("uid")
        sids=meta.get("sids") or []
        sid=str(uid) if uid is not None else (str(sids[0]) if sids else "")
        if not sid:continue
        identity="ACIS:"+sid
        if identity in seen:continue
        seen.add(identity)
        station={"station_id":identity,"name":str(meta.get("name") or "Unnamed station")[:100],
                 "state":str(meta.get("state") or "")[:3],"lat":round(lat,5),"lon":round(lon,5),
                 "source_ids":[str(v)[:55] for v in sids[:8]],"source":"RCC-ACIS daily station data"}
        nearest=sorted(((distance_miles((lat,lon),coords),town) for town,coords in TOWNS.items()))
        station["nearest_town"]=nearest[0][1]
        station["nearest_town_distance_mi"]=round(nearest[0][0],1)
        if nearest[0][0]>MAX_DISTANCE_MI:continue
        stations.append(station)
        rows=entry.get("data") or []
        expected_days=(end-start).days+1
        for row_index,row in enumerate(rows):
            if not isinstance(row,(list,tuple)):continue
            if len(row)==3 and isinstance(row[0],str) and len(row[0])==10:
                try:
                    day=parseday(row[0])
                except (TypeError,ValueError):continue
                snow_raw,liquid_raw=row[1],row[2]
                date_source="explicit_acis_reported_date"
            elif len(row)==2 and len(rows)==expected_days:
                # MultiStnData range responses return [snow, precip] for
                # each sequential requested day WITHOUT a date column.
                # Never infer dates if the returned row count differs.
                day=start+dt.timedelta(days=row_index)
                snow_raw,liquid_raw=row
                date_source="requested_range_index"
            else:
                continue
            if day<start or day>end:continue
            snow,snow_quality,snow_clock,snow_flag=decode_amount(snow_raw)
            liquid,liquid_quality,liquid_clock,liquid_flag=decode_amount(liquid_raw)
            if snow_quality=="missing" and liquid_quality=="missing":continue
            observations.append({
                "station_id":identity,"reported_date":day.isoformat(),
                "date_mapping":date_source,
                "snowfall_in":snow,"snow_quality":snow_quality,
                "precipitation_in":liquid,"precip_quality":liquid_quality,
                "snow_observation_clock_raw":snow_clock,
                "precip_observation_clock_raw":liquid_clock,
                "snow_flag":snow_flag,"precip_flag":liquid_flag,
                "observation_interval_verified":False,
                "note":"ACIS reported date is not verified as a local midnight-to-midnight interval.",
            })
            if len(observations)>=MAX_REPORTS:break
        if len(observations)>=MAX_REPORTS:break
    return stations, observations

def find_prior_capture(case, start=None):
    """Find a frozen archived forecast capture made before event day 1
    (or before an explicitly widened verification start date).

    Preserves source issue/retrieval times; never uses after-the-fact guidance.
    """
    day=start or parseday(case["start_date"])
    cutoff=dt.datetime.combine(day,dt.time.min,tzinfo=TZ).astimezone(UTC)
    candidates=[]
    for record in case.get("timeline",[]):
        try:
            stamp=parseutc(record["captured_at"])
            if stamp<cutoff:candidates.append(stamp)
        except (KeyError,ValueError,TypeError):pass
    if not candidates:return None
    stamp=max(candidates)
    month=stamp.strftime("%Y-%m")
    name=stamp.strftime("%Y%m%dT%H%M%SZ")+".json"
    path=DATA/"snapshots"/month/name
    if not path.is_file():return None
    return stamp,path

def forecast_reference(case):
    found=find_prior_capture(case)
    if not found:return {"status":"no_prior_capture","daily_forecasts":[],
                          "note":"No frozen pre-event model capture was found; none will be reconstructed."}
    captured,path=found
    snap=load(path,{})
    by_place=snap.get("locations") or {}
    end=parseday(case["end_date"])
    start=parseday(case["start_date"])
    if (end-start).days>MAX_CASE_DAYS:
        return {"status":"unsupported_span","daily_forecasts":[]}
    forecasts=[]
    for town,models in by_place.items():
        if town not in TOWNS or not isinstance(models,dict):continue
        for model,info in models.items():
            if model not in ("GFS","ECMWF","GEM","ICON"):continue
            daily=info.get("daily") or {}
            dates=daily.get("time") or []
            unit=info.get("units",{}).get("snowfall_sum")
            for i,day in enumerate(dates):
                if day<start.isoformat() or day>end.isoformat():continue
                snowfall=daily.get("snowfall_sum") or []
                value=snowfall[i] if i<len(snowfall) else None
                if not isinstance(value,(int,float)) or not math.isfinite(value) or value<0:continue
                if unit=="cm":value/=2.54
                elif unit not in ("in","inch"):continue
                forecasts.append({"town":town,"model":model,"calendar_date":day,"modeled_daily_snow_in":round(value,3)})
    return {"status":"pre_event_capture","captured_at":captured.isoformat(),
            "snapshot_path":str(path.relative_to(DATA.parent)),
            "daily_forecasts":forecasts[:500],
            "note":"Model daily calendar windows have NOT been matched to station observation-day windows. Do not calculate an error score."}

# Signal kinds with a station measurement. Light snow is scored on snowfall like snow (2026-12-15).
MEASURED_KIND={"snow":"snow","light_snow":"snow","precipitation":"precipitation"}

def eligible_cases(catalog,today):
    result=[]
    for case in catalog.get("events",[]):
        try:
            start=parseday(case["start_date"])
            end=parseday(case["end_date"])
        except (TypeError,KeyError,ValueError):continue
        if start>end or (end-start).days>MAX_CASE_DAYS:continue
        if end>=today-dt.timedelta(days=21) and start<=today+dt.timedelta(days=1):
            result.append(case)
    # The 30-case cap used to keep catalog order and silently dropped measurable cases (on 2026-12-15 it
    # dropped 29 of 59, including snow-20261214). Measurable kinds first, newest first, then the rest.
    result.sort(key=lambda c:(c.get("kind") not in MEASURED_KIND,-parseday(c["end_date"]).toordinal(),c.get("id","")))
    return result[:30]

def build_reports(cases,stations,observations,today):
    by_id={s["station_id"]:s for s in stations}
    out=[]
    for case in cases:
        start=parseday(case["start_date"])
        end=parseday(case["end_date"])
        measured=MEASURED_KIND.get(case["kind"])
        category={"snow":"snowfall_in","precipitation":"precipitation_in"}.get(measured)
        # Pre-event station values remain in the raw archive, not in the
        # event-evidence list; reported dates can still cover earlier hours.
        earliest=start
        latest=end+dt.timedelta(days=2)
        suitable=[o for o in observations if
                  earliest<=parseday(o["reported_date"])<=latest and
                  category and o.get(category) is not None and
                  o.get("snow_quality" if category=="snowfall_in" else "precip_quality")=="measured" and
                  o["station_id"] in by_id]
        # Prefer recently reported and close stations; these are station daily reports, not storm totals.
        suitable.sort(key=lambda o:(
            by_id[o["station_id"]]["nearest_town"]!="Wentzville",
            by_id[o["station_id"]]["nearest_town_distance_mi"],
            o["reported_date"],o["station_id"]))
        rows=[]
        for o in suitable[:45]:
            station=by_id[o["station_id"]]
            rows.append({
                "station_id":o["station_id"],"station_name":station["name"],
                "near_town":station["nearest_town"],
                "distance_to_near_town_mi":station["nearest_town_distance_mi"],
                "reported_date":o["reported_date"],
                "value_in":o[category],
                "quantity":"daily snowfall" if category=="snowfall_in" else "daily liquid precipitation",
                "raw_observation_clock":o["snow_observation_clock_raw"] if category=="snowfall_in" else o["precip_observation_clock_raw"],
                "measurement_interval_verified":False
            })
        ref=forecast_reference(case) if category else {"status":"unsupported_variable","daily_forecasts":[]}
        totals=None
        if category and end<today:
            totals=event_totals.score_event(case,measured,stations,observations,list(TOWNS),
                                            find_prior_capture,lambda p:load(p,{}))
            if totals.get("forecast_capture"):
                totals["forecast_capture"]["snapshot_path"]=str(pathlib.Path(totals["forecast_capture"]["snapshot_path"]).relative_to(DATA.parent))
        reason=("Daily station observation windows have not been verified against model calendar-day windows."
                if category and rows else
                "No compatible measured daily station reports are available yet." if category else
                "No supported daily station measurement for this signal type.")
        status=("observations_available_timing_review_required" if rows
                else "awaiting_observations" if category else "measurement_type_not_connected")
        if end>=today:
            status="event_window_not_complete" if category else status
        out.append({
            "event_id":case["id"],"kind":case["kind"],"title":case["title"],
            "forecast_dates":{"start":case["start_date"],"end":case["end_date"]},
            "observation_status":status,
            "verification_status":"scored_event_total" if totals and totals["status"]=="scored" else "not_scored",
            "verification_reason":(("Scored as a clock-independent event total; daily errors remain unscored." if totals and totals["status"]=="scored"
                                    else reason+(" Event-total check: "+totals["reason"]+"." if totals else ""))
                                   if end<today else "Forecast window not yet over; "+reason),
            "event_total_verification":totals,
            "actual_observed_storm_total_in":None,
            "forecast_error_in":None,"model_skill":None,
            "station_daily_reports":rows,
            "station_count":len({r["station_id"] for r in suitable}),
            "daily_report_count":len(suitable),
            "forecast_reference":ref,
            "safety_note":"Stations report daily measurements, NOT an observed 48-hour storm total. Dates and locations may not align with model forecasts."
        })
    return out

def retain_recent_measurements(prior_stations, prior_records, fresh_stations,
                               fresh_records, today):
    """Refresh station values without losing earlier days, including corrections.

    The raw regional cache is bounded. Long-lived event-specific evidence is
    retained separately in report.json so completed case files persist.
    """
    cutoff=today-dt.timedelta(days=100)
    stations={}
    for station in prior_stations+fresh_stations:
        identity=station.get("station_id")
        if identity:stations[identity]=station
    reports={}
    for row in prior_records+fresh_records:
        station=row.get("station_id")
        date=row.get("reported_date")
        if not station or station not in stations or not date:continue
        try:
            if parseday(date)<cutoff:continue
        except (TypeError,ValueError):continue
        reports[(station,date)]=row
    selected=sorted(reports.values(),key=lambda r:(r["reported_date"],r["station_id"]))
    relevant={r["station_id"] for r in selected}
    return [stations[x] for x in sorted(relevant)],selected

def main():
    now=dt.datetime.now(UTC)
    today=now.astimezone(TZ).date()
    catalog=load(EVENTS/"catalog.json",{})
    cases=eligible_cases(catalog,today)
    prior=load(OUT/"observations.json",{})
    previous_cases=load(OUT/"report.json",{}).get("events",[])
    station_data=[]
    obs=[]
    provider_state="not_requested"
    retrieval_time=None
    provider_error=None
    url=None
    if cases:
        # Margin covers event-total windows widened by up to MAX_EXPAND days plus the E+1 report.
        margin=event_totals.MAX_EXPAND+2
        start=max(today-dt.timedelta(days=25), min(parseday(c["start_date"]) for c in cases)-dt.timedelta(days=margin))
        end=min(today, max(parseday(c["end_date"]) for c in cases)+dt.timedelta(days=margin))
        try:
            provider,url=fetch_observations(start,end)
            station_data,obs=normalize_provider(provider,start,end)
            provider_state="retrieved"
            retrieval_time=now.isoformat()
            for record in obs:
                record["source_checked_at"]=retrieval_time
        except Exception as exc:
            provider_error=str(exc)[:300]
            provider_state="unavailable"
            if prior.get("schema")==1:
                station_data=prior.get("stations",[])
                obs=prior.get("reports",[])
                retrieval_time=prior.get("retrieved_at")
                provider_state="cached_previous_capture"
    if provider_state=="retrieved" and prior.get("schema")==1:
        station_data,obs=retain_recent_measurements(
            prior.get("stations",[]),prior.get("reports",[]),station_data,obs,today)
    elif not cases and prior.get("schema")==1:
        station_data,obs=retain_recent_measurements(
            prior.get("stations",[]),prior.get("reports",[]),[],[],today)
        retrieval_time=prior.get("retrieved_at")
        provider_state="cached_previous_capture"
    payload={
        "schema":1,"generated_at":now.isoformat(),
        "retrieved_at":retrieval_time,"provider":"RCC-ACIS MultiStnData",
        "provider_endpoint":SOURCE,"provider_status":provider_state,
        "provider_error":provider_error,
        "stations":station_data,"reports":obs,
        "limitations":["Station daily reporting window may not match calendar day.",
            "Trace and accumulated/multiday values are not numeric zero.",
            "Station reports are not ground truth at nearby towns without geospatial context.",
            "No total snowfall from a daily reported date without interval harmonization.",
            "Independent ACIS station observations are never overwritten by modeled forecasts."],
    }
    save(OUT/"observations.json",payload)
    summaries=build_reports(cases,station_data,obs,today)
    by_event={e["event_id"]:e for e in previous_cases if isinstance(e,dict) and e.get("event_id")}
    for event in summaries:
        by_event[event["event_id"]]=event
    # Do not delete completed case evidence when an event ages out of the
    # short-term provider query. Event IDs remain the permanent join keys.
    summaries=sorted(by_event.values(),
         key=lambda e:(e.get("forecast_dates",{}).get("start",""),e["event_id"]),
         reverse=True)
    report={
        "schema":1,"generated_at":now.isoformat(),
        "source_latest_observation_capture":retrieval_time,
        "provider_status":provider_state,"provider_error":provider_error,
        "source":"RCC-ACIS daily station reports (snowfall and liquid precipitation)",
        "observed_station_count":len(station_data),
        "reported_station_days":len(obs),
        "cases_reviewed":len(summaries),
        "cases_with_daily_reports":sum((x.get("daily_report_count") or 0)>0 for x in summaries),
        "cases_scored":sum(x.get("verification_status")=="scored_event_total" for x in summaries),
        "verification_policy":"daily errors fail closed; snow/precipitation events scored only as clock-independent event totals (event_totals.py)",
        "events":summaries,
    }
    save(OUT/"report.json",report)
    print("Verification: %s stations, %s station-days, %s cases, %s event-total scores"
          %(len(station_data),len(obs),len(summaries),report["cases_scored"]))

if __name__=="__main__":
    main()
