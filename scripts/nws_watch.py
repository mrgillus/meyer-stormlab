"""NWS product watcher (owner request 2026-12-10): archive NWS St. Louis products and alerts for our area,
and push new ones to the owner's phone through ntfy.

Every run (about 5 min): active alerts at the 8 page locations; the latest LSX AFD, HWO, SPS and WSW
products; the LSX decision-support briefing PDF. Each new item is written once to $NWS_DATA (data branch
archive/nws-products, add-only, with NWS issue time and our fetch time) and, if NTFY_TOPIC is set, pushed.
Items already archived are never re-sent. Items older than MAX_AGE_H are archived without a push, so a
first run or a long outage does not flood the phone. Research archive only; nothing on the page.
"""
import datetime as dt
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

DATA = Path(os.environ.get("NWS_DATA", "nws-data"))
UA = "StormLab weather research (automated; github actions)"
API = "https://api.weather.gov"
DSS_URL = "https://www.weather.gov/media/lsx/DssPacket.pdf"
PLACES = {"Wentzville": (38.8114, -90.8529), "St. Louis": (38.6270, -90.1994), "St. Charles": (38.7881, -90.4974),
          "Affton": (38.5581, -90.3366), "Wildwood": (38.5920, -90.5587), "Washington": (38.5584, -91.0121),
          "Belleville": (38.5201, -89.9839), "Alton": (38.8906, -90.1843)}
PRODUCTS = {"WSW": "Winter weather message", "SPS": "Special weather statement", "HWO": "Hazardous weather outlook",
            "AFD": "Forecast discussion"}
WINTER = re.compile(r"\b(snow|sleet|freezing rain|ice|winter|wintry|blizzard)\b", re.I)
MAX_AGE_H = 3


def get(url, accept="application/geo+json"):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def save(rel, obj):
    p = DATA / rel
    if p.exists():
        return False
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(obj if isinstance(obj, bytes) else (json.dumps(obj, indent=1) + "\n").encode())
    return True


def recent(iso, now):
    try:
        t = dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return False
    return now - t <= dt.timedelta(hours=MAX_AGE_H)


def alerts(now):
    out, seen = [], {}
    for place, (lat, lon) in PLACES.items():
        for f in json.loads(get(f"{API}/alerts/active?point={lat},{lon}")).get("features", []):
            p = f["properties"]
            seen.setdefault(p["id"], dict(p, places=[]))["places"].append(place)
    for aid, p in seen.items():
        key = hashlib.sha256(aid.encode()).hexdigest()[:24]
        rec = dict(kind="alert", id=aid, event=p.get("event"), headline=p.get("headline"), sent=p.get("sent"),
                   onset=p.get("onset"), ends=p.get("ends"), severity=p.get("severity"), places=sorted(p["places"]),
                   description=p.get("description"), instruction=p.get("instruction"), fetched=now.isoformat())
        if save(f"alerts/{key}.json", rec):
            out.append(dict(title=f"NWS: {p.get('event')} ({', '.join(rec['places'][:3])})",
                            body=p.get("headline") or "", priority="high" if "Warning" in (p.get("event") or "") else "default",
                            tags="warning", click=f"https://forecast.weather.gov/MapClick.php?lat=38.627&lon=-90.199",
                            push=recent(p.get("sent"), now)))
    return out


def products(now):
    out = []
    office = None  # office-wide listing, fetched once only if a typed route lists nothing
    for code, name in PRODUCTS.items():
        graph = []
        for url in (f"{API}/products/types/{code}/locations/LSX", f"{API}/products?type={code}&office=KLSX",
                    f"{API}/products?type={code}&location=LSX"):
            try:
                graph = json.loads(get(url, "application/ld+json")).get("@graph", [])
            except urllib.error.HTTPError as e:
                print(code, url.split("/products")[1], "HTTP", e.code)
                continue
            graph = [g for g in graph if g.get("issuingOffice", "KLSX") == "KLSX"]
            if graph:
                break
        if not graph:
            if office is None:
                try:
                    office = json.loads(get(f"{API}/products?office=KLSX&limit=500",
                                            "application/ld+json")).get("@graph", [])
                except urllib.error.HTTPError as e:
                    print("office listing HTTP", e.code)
                    office = []
                counts = {}
                for g in office:
                    counts[g.get("productCode")] = counts.get(g.get("productCode"), 0) + 1
                print("office listing codes:", dict(sorted(counts.items())))
            graph = [g for g in office if g.get("productCode") == code]
        if not graph and code == "HWO":
            # Diagnostic: LSX normally issues an HWO daily, yet every route lists none. Show what the national
            # HWO listing holds so the right route or filter can be chosen.
            try:
                nat = json.loads(get(f"{API}/products/types/HWO", "application/ld+json")).get("@graph", [])
                offices = {}
                for g in nat:
                    offices[g.get("issuingOffice")] = offices.get(g.get("issuingOffice"), 0) + 1
                print("HWO national listing:", len(nat), "items;", "KLSX-like:",
                      {k: v for k, v in offices.items() if k and "LSX" in k}, "sample:",
                      [(g.get("issuingOffice"), g.get("wmoCollectiveId"), g.get("issuanceTime")) for g in nat[:3]])
            except urllib.error.HTTPError as e:
                print("HWO national listing HTTP", e.code)
        print(code, "listed:", len(graph), (graph[0].get("issuanceTime") if graph else ""))
        for item in graph[:3]:
            rel = f"products/{code}/{item['id']}.json"
            if (DATA / rel).exists():
                continue
            full = json.loads(get(f"{API}/products/{item['id']}", "application/ld+json"))
            text = full.get("productText") or ""
            save(rel, dict(kind="product", code=code, id=item["id"], issued=full.get("issuanceTime"),
                           fetched=now.isoformat(), text=text))
            if code == "AFD" and not WINTER.search(text):
                continue
            first = next((l.strip() for l in text.splitlines()[8:40] if len(l.strip()) > 30), "")
            out.append(dict(title=f"NWS St. Louis: {name}", body=first[:240],
                            priority="low" if code == "AFD" else "default", tags="memo",
                            click=f"https://forecast.weather.gov/product.php?site=LSX&issuedby=LSX&product={code}",
                            push=recent(full.get("issuanceTime"), now)))
    return out


def dss(now):
    try:
        pdf = get(DSS_URL, "application/pdf")
    except urllib.error.HTTPError as e:
        print("DSS packet not available:", e.code)
        return []
    if not pdf.startswith(b"%PDF"):
        return []
    h = hashlib.sha256(pdf).hexdigest()[:24]
    if not save(f"dss/{h}.pdf", pdf):
        return []
    save(f"dss/{h}.json", dict(kind="dss", sha256_24=h, url=DSS_URL, fetched=now.isoformat(), bytes=len(pdf)))
    return [dict(title="NWS St. Louis: new briefing packet", body="Updated decision-support packet (PDF).",
                 priority="high", tags="memo", click=DSS_URL, push=True)]


def notify(items, topic, post=None):
    post = post or (lambda url, data, headers: urllib.request.urlopen(
        urllib.request.Request(url, data=data, headers=headers, method="POST"), timeout=20))
    sent = 0
    for it in items:
        if not it["push"] or not topic:
            continue
        headers = {"Title": it["title"].encode("ascii", "replace").decode(), "Priority": it["priority"],
                   "Tags": it["tags"], "Click": it["click"]}
        post(f"https://ntfy.sh/{topic}", it["body"].encode(), headers)
        sent += 1
    return sent


def main():
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    items, errors = [], []
    for fn in (alerts, products, dss):
        try:
            items += fn(now)
        except Exception as e:  # noqa: BLE001 - one source failing must not block the others
            errors.append(f"{fn.__name__}: {e}")
    sent = notify(items, os.environ.get("NTFY_TOPIC", "").strip())
    print(f"new items {len(items)}, pushed {sent}, errors {errors}")
    return 1 if len(errors) == 3 else 0


if __name__ == "__main__":
    sys.exit(main())
