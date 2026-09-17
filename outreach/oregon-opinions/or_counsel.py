#!/usr/bin/env python3
"""Rank Oregon appellate counsel by brief count, from published opinions.

1. Page CourtListener's free search API for Oregon COA + Supreme Court opinions.
2. Download each opinion PDF from CourtListener's public storage bucket.
3. Parse the counsel block ("... argued the cause for appellant. Also on the
   brief was ...") and tally attorneys and firms.
"""
import json, re, sys, time, os, subprocess, csv, collections
from concurrent.futures import ThreadPoolExecutor
import urllib.request, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
UA = "Mozilla/5.0 toa-poc research (kevin.x.stone@gmail.com)"
SINCE = sys.argv[1] if len(sys.argv) > 1 else "2024-09-01"
PDF_DIR = os.path.join(HERE, "pdfs"); os.makedirs(PDF_DIR, exist_ok=True)

def get(url, binary=False, tries=4):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
                return data if binary else json.loads(data)
        except Exception as e:
            if i == tries - 1: print("FAIL", url, e, file=sys.stderr); return None
            time.sleep(3 * (i + 1))

# ---- 1. search ---------------------------------------------------------------
results_path = os.path.join(HERE, f"or_search_{SINCE}.json")
if os.path.exists(results_path):
    results = json.load(open(results_path))
else:
    results = []
    url = ("https://www.courtlistener.com/api/rest/v4/search/?" +
           urllib.parse.urlencode({"type": "o", "court": "orctapp or",
                                   "filed_after": SINCE, "order_by": "dateFiled desc"}))
    page = 0
    while url:
        d = get(url)
        if not d: break
        results.extend(d["results"]); page += 1
        print(f"search page {page}: {len(results)}/{d.get('count')}", file=sys.stderr)
        url = d.get("next"); time.sleep(1.2)
    json.dump(results, open(results_path, "w"))
print(f"{len(results)} opinions since {SINCE}", file=sys.stderr)

# ---- 2. download -------------------------------------------------------------
def fetch(r):
    out = []
    for o in r["opinions"]:
        lp = o.get("local_path"); dl = o.get("download_url")
        if not (lp or dl): continue
        path = os.path.join(PDF_DIR, f"{o['id']}.pdf")
        if not os.path.exists(path) or os.path.getsize(path) == 0:
            data = None
            if dl: data = get(dl, binary=True, tries=2)
            if not data and lp: data = get("https://storage.courtlistener.com/" + lp, binary=True, tries=2)
            if data: open(path, "wb").write(data)
            time.sleep(0.6)
        if os.path.exists(path) and os.path.getsize(path) > 0: out.append((r, o, path))
    return out

items = []
with ThreadPoolExecutor(max_workers=3) as ex:
    for chunk in ex.map(fetch, results): items.extend(chunk)
print(f"{len(items)} PDFs on disk", file=sys.stderr)

# ---- 3. parse ----------------------------------------------------------------
GOV = re.compile(r"Attorney General|Solicitor General|Public Defender|Public Defense|Deputy Defender|Chief Defender|"
                 r"District Attorney|County Counsel|City Attorney|Department of Justice|Oregon Department|"
                 r"Legislative Counsel|Federal Public Defender|U\.?S\.? Attorney", re.I)
TITLE_WORDS = re.compile(r"^(Deputy|Assistant|Chief|Senior|Attorney|Solicitor|Public|Legislative|Special|Certified|Law|Of Counsel)", re.I)

def text_of(path):
    try:
        return subprocess.run(["pdftotext", "-l", "3", "-layout", path, "-"], capture_output=True, text=True, timeout=60).stdout
    except Exception:
        return ""

def counsel_block(t):
    t = re.sub(r"[ \t]+", " ", t)
    lines = [l.strip() for l in t.splitlines()]
    body = " ".join(lines)
    # block runs from "Argued and submitted"/"Submitted" to "Before "
    m = re.search(r"((?:Argued and s|S)ubmitted[^.]*\.)(.*?)(?:\bBefore\b|\bPER CURIAM\b)", body, re.S)
    if not m:
        m = re.search(r"(On (?:respondent|appellant|petitioner)[^.]*\.)(.*?)(?:\bBefore\b)", body, re.S)
    return m.group(2) if m else ""

def split_people(s):
    # "A, Title, and B, Title" -> names; keep firm-like tokens separately
    s = s.replace(" and ", ", ")
    parts = [p.strip(" .") for p in s.split(",")]
    return [p for p in parts if p]

NAME_RE = re.compile(r"^[A-Z][A-Za-z'’\-\.]+(?: [A-Z][A-Za-z'’\-\.]*){1,4}$")
FIRM_RE = re.compile(r"(LLP|LLC|P\.?C\.?|PC|Law Group|Law Office|Law Offices|Attorneys|& |Firm|Associates|Legal|Advocates|Center|Project|Foundation|Inc\.?|Trial Lawyers|Youth, Rights)", re.I)
SUFFIX = re.compile(r"\b(Jr\.?|Sr\.?|II|III|IV)$")

def parse(block):
    """Yield (attorney, firm_or_title, role_party, is_gov)."""
    out = []
    # sentences about parties
    for sent in re.split(r"(?<=\.)\s+(?=[A-Z])", block):
        s = sent.strip()
        if not s: continue
        m = re.match(r"(.+?)\s+(?:argued the cause|filed the briefs?|filed the (?:opening|reply|answering|supplemental|amicus)[^ ]* briefs?|waived appearance)\s*(?:for|on behalf of)?\s*(.*?)(?:\.|$)", s)
        also = re.match(r"(?:Also on|With (?:him|her|them) on|On) the (?:briefs?|reply briefs?|opening briefs?|answering briefs?|amicus[^ ]* briefs?)\s+(?:was|were)\s+(.+?)\.?$", s)
        if m:
            people_str, party = m.group(1), m.group(2)
        elif also:
            people_str, party = also.group(1), ""
        else:
            continue
        toks = split_people(people_str)
        gov = bool(GOV.search(people_str))
        firm = next((t for t in toks if FIRM_RE.search(t) and not NAME_RE.match(t)), "")
        titles = [t for t in toks if TITLE_WORDS.match(t) or GOV.search(t)]
        names = [t for t in toks if NAME_RE.match(t) and not TITLE_WORDS.match(t) and not GOV.search(t)
                 and not FIRM_RE.search(t) and not re.match(r"^(Portland|Salem|Eugene|Bend|Oregon|Medford|Lake Oswego|Hillsboro|Beaverton|Tigard)$", t)]
        for n in names:
            out.append((n, firm or (titles[0] if titles else ""), party.strip()[:60], gov or bool(GOV.search(firm)) or any(GOV.search(t) for t in titles)))
    return out

rows = []
for r, o, path in items:
    blk = counsel_block(text_of(path))
    for name, firm, party, gov in parse(blk):
        rows.append({"attorney": name, "firm": firm, "gov": gov, "party": party,
                     "case": r["caseName"], "court": r["court_id"], "date": r["dateFiled"],
                     "url": "https://www.courtlistener.com" + r["absolute_url"]})

with open(os.path.join(HERE, "or_counsel_rows.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)

by_att = collections.Counter(); att_firm = {}; att_gov = {}
for x in rows:
    by_att[x["attorney"]] += 1
    att_firm.setdefault(x["attorney"], collections.Counter())[x["firm"]] += 1
    att_gov[x["attorney"]] = att_gov.get(x["attorney"], False) or x["gov"]
by_firm = collections.Counter(x["firm"] for x in rows if x["firm"] and not x["gov"])

print(f"\n{len(rows)} counsel appearances parsed from {len(items)} opinions\n")
print("=== PRIVATE attorneys (appearances in written opinions) ===")
for a, n in [(a, n) for a, n in by_att.most_common() if not att_gov[a]][:60]:
    print(f"{n:4d}  {a:32s} {att_firm[a].most_common(1)[0][0]}")
print("\n=== PRIVATE firms / orgs ===")
for f_, n in by_firm.most_common(40): print(f"{n:4d}  {f_}")
print("\n=== GOVERNMENT attorneys (top 15) ===")
for a, n in [(a, n) for a, n in by_att.most_common() if att_gov[a]][:15]:
    print(f"{n:4d}  {a:32s} {att_firm[a].most_common(1)[0][0]}")
