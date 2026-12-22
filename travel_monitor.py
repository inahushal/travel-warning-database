"""Travel Warning Database: US, UK and Canada government advice.

Run:  pip install requests
      python travel_monitor.py
Writes current.csv, history.csv (one row per new or changed warning) and index.html.

Levels 1-4 are a simplified conversion for comparison; read the official advice.
UK: 1 = no advice against travel (or no flag), 2 = advises against travel to parts,
3 = all but essential travel (whole country), 4 = all travel (whole country).
"""
import csv
import html
import re
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import requests

HEADERS = {"User-Agent": "travel-warning-database (student portfolio project)"}
FIELDS = ["country", "source", "level", "original", "regional", "updated", "link", "fetched"]
ALIASES = {"burma": "myanmar", "turkiye": "turkey", "swaziland": "eswatini",
           "capeverde": "caboverde", "usa": "unitedstates", "macau": "macao",
           "kyrgyzrepublic": "kyrgyzstan", "congo": "republiccongo",
           "republicofcongo": "republiccongo", "democraticrepublicofcongo": "drcongo",
           "democraticrepubliccongo": "drcongo"}
# Flag codes: Canada's feed supplies most; these fill gaps.
ISO = {"palestine": "ps", "westernsahara": "eh", "kosovo": "xk"}
NOW = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")


def get(url):
    for attempt in range(4):
        try:
            r = requests.get(url, headers=HEADERS, timeout=60)
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError) as e:
            print(f"  retry {attempt + 1}: {url} ({type(e).__name__})")
            time.sleep(10 * (attempt + 1))
    raise SystemExit(f"Could not download {url}")


def row(country, source, level, original, regional, updated, link):
    return dict(zip(FIELDS, [country.strip(), source, str(level), original, regional,
                             str(updated or "")[:10], link, NOW]))


def us():
    out = []
    for a in get("https://cadataapi.state.gov/api/TravelAdvisories"):
        m = re.match(r"(.+?)\s*[-–]\s*Level (\d):\s*(.+)", a.get("Title", ""))
        if m:
            out.append(row(m[1].replace(" Travel Advisory", ""), "US", m[2], m[3].strip(), "", a.get("Updated"), a.get("Link", "")))
    return out


def canada():
    data = get("https://data.international.gc.ca/travel-voyage/index-updated.json")["data"]
    out = []
    for c in data.values():
        eng = c.get("eng", {})
        published = c.get("date-published") or {}
        ISO[key(c.get("country-eng") or eng.get("name", ""))] = str(c.get("country-iso", "")).lower()
        out.append(row(c.get("country-eng") or eng.get("name", ""), "Canada",
                       int(c["advisory-state"]) + 1, eng.get("advisory-text", ""),
                       "yes" if c.get("has-regional-advisory") else "",
                       published.get("date") if isinstance(published, dict) else published,
                       "https://travel.gc.ca/destinations/" + eng.get("url-slug", "")))
    return out


def uk():
    base = "https://www.gov.uk/api/content"
    out = []
    for child in get(base + "/foreign-travel-advice")["links"]["children"]:
        page = get(base + child["base_path"])
        details = page["details"]
        status = details.get("alert_status") or []
        if "avoid_all_travel_to_whole_country" in status:
            level = 4
        elif "avoid_all_but_essential_travel_to_whole_country" in status:
            level = 3
        else:
            level = 2 if status else 1
        text = ", ".join(s.replace("_", " ") for s in status) or "no advice against travel"
        out.append(row(details["country"]["name"], "UK", level, text,
                       "yes" if any(s.endswith("_parts") for s in status) else "",
                       page.get("public_updated_at"), "https://www.gov.uk" + child["base_path"]))
        time.sleep(0.3)
    return out


def key(name):
    k = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    k = re.sub(r"\(.*?\)|, the$", "", k).replace("&", "and")
    k = re.sub(r"\bsaint\b", "st", k)
    k = re.sub(r"\bthe\b", "", k)
    k = re.sub(r"[^a-z]", "", k)
    return ALIASES.get(k, k)


def flag(k):
    code = ISO.get(k, "")
    if not re.fullmatch("[a-z]{2}", code):
        return ""
    return (f"<img src='https://flagcdn.com/w40/{code}.png' width='24' alt='' loading='lazy' "
            "style='vertical-align:middle;margin-right:8px'>")


def read(path):
    if not Path(path).exists():
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def write(path, rows, fields=FIELDS):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def build_page(rows, changes):
    table = {}
    for r in rows:
        table.setdefault(key(r["country"]), {"name": r["country"]})[r["source"]] = r
    colors = {"1": "#2e7d4f", "2": "#8a6d00", "3": "#c25100", "4": "#b3261e"}

    def cell(r):
        if not r:
            return "<td>–</td>"
        note = " + regional warnings" if r["regional"] else ""
        return (f"<td><a style='color:{colors.get(r['level'], '#555')}' href='{html.escape(r['link'])}'>"
                f"<b>{r['level']}</b> {html.escape(r['original'] + note)}</a></td>")

    body = "".join(
        f"<tr><th>{flag(key(v['name']))}{html.escape(v['name'])}</th>{cell(v.get('US'))}{cell(v.get('UK'))}{cell(v.get('Canada'))}</tr>"
        for v in sorted(table.values(), key=lambda v: v["name"]))
    recent = "".join(
        f"<li>{c['fetched'][:10]}: {html.escape(c['country'])} ({c['source']}) "
        f"level {c['previous']} to {c['level']}</li>"
        for c in [c for c in changes if c.get("previous")][-30:][::-1]) or (
        f"<li>No level changes from {min((c['fetched'] for c in changes), default=NOW)[:10]} "
        f"to {NOW[:10]}.</li>")
    Path("index.html").write_text(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Travel Warning Database</title>
<style>body{{font-family:system-ui,sans-serif;max-width:1100px;margin:auto;padding:16px;color:#222;background:#fff}}
input{{font-size:16px;padding:8px;width:100%;box-sizing:border-box}}.wrap{{overflow-x:auto}}
table{{border-collapse:collapse;width:100%;font-size:14px}}th,td{{text-align:left;padding:8px;border-bottom:1px solid #ddd}}
a{{text-decoration:none}}</style></head><body>
<h1>Travel Warning Database</h1>
<p>US, UK and Canadian government advice, checked {NOW} UTC. Levels run from 1 (lowest) to 4 (highest).
They are a simplified conversion, so read the official advice before travelling.</p>
<p>Contains public sector information licensed under the Open Government Licence v3.0, and information
licensed under the Open Government Licence – Canada.</p>
<h2>Recent level changes</h2><ul>{recent}</ul>
<h2>All countries</h2><input id="q" placeholder="Search for a country" aria-label="Search for a country">
<div class="wrap"><table><tr><th>Country</th><th>US</th><th>UK</th><th>Canada</th></tr>{body}</table></div>
<script>q.oninput=()=>document.querySelectorAll("tr").forEach((r,i)=>{{
if(i)r.hidden=!r.cells[0].textContent.toLowerCase().includes(q.value.toLowerCase())}})</script>
</body></html>""", encoding="utf-8")


def main():
    rows = []
    for name, source in [("US", us), ("Canada", canada), ("UK", uk)]:
        print("Downloading", name)
        got = source()
        print(f"  {len(got)} countries")
        if len(got) < 150:     # a partial or changed feed must not overwrite good data
            raise SystemExit(f"{name}: too few records. The feed format may have changed.")
        # keep one entry per country (the most recently updated one)
        rows += {key(r["country"]): r for r in sorted(got, key=lambda r: r["updated"])}.values()
    old = {(key(r["country"]), r["source"]): r for r in read("current.csv")}
    history = read("history.csv")
    for r in rows:
        before = old.get((key(r["country"]), r["source"]))
        if not before or (before["level"], before["original"], before["regional"]) != (
                r["level"], r["original"], r["regional"]):
            history.append({**r, "previous": before["level"] if before else ""})
    write("current.csv", rows)
    write("history.csv", history, FIELDS + ["previous"])
    build_page(rows, history)
    print("Done: index.html, current.csv, history.csv")


if __name__ == "__main__":
    main()
