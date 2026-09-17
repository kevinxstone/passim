#!/usr/bin/env python3
"""Parse counsel blocks from the cached Oregon opinion PDFs and rank."""
import json, re, os, subprocess, csv, collections, sys

HERE = os.path.dirname(os.path.abspath(__file__))
results = json.load(open(os.path.join(HERE, "or_search_2024-09-01.json")))
PDF_DIR = os.path.join(HERE, "pdfs"); TXT_DIR = os.path.join(HERE, "txt"); os.makedirs(TXT_DIR, exist_ok=True)

GOV = re.compile(r"Attorney General|Solicitor General|Public Defender|Public Defense|Deputy Defender|Chief Defender|Appellate Section|"
                 r"District Attorney|County Counsel|City Attorney|Department of Justice|Oregon Department|Disciplinary Counsel|"
                 r"Legislative Counsel|Federal Public Defender|U\.?S\.? Attorney|Oregon State Bar", re.I)
PD_CONTRACT = re.compile(r"Multnomah Defenders|Metropolitan Public Defender|Youth, Rights|Rights & Justice|Legal Aid|Oregon Law Center|"
                         r"Disability Rights|ACLU|Innocence|Crag Law|Justice Law|Public Defense", re.I)
TITLE = re.compile(r"^(Deputy|Assistant|Chief|Senior|Attorney at Law|Solicitor|Public Defender|Legislative|Special|Certified|Of Counsel|"
                   r"Attorney General|pro hac vice|Judge|Presiding|Senior Judge)", re.I)
FIRM_HINT = re.compile(r"(LLP|LLC|L\.L\.C|P\.?C\b|PC\b|Law Group|Law Office|Law Offices|Attorneys|&|Firm|Associates|Legal|Advocates|Center|"
                       r"Project|Foundation|Inc\b|Trial Lawyers|Defenders|Justice|Law\b|Partners|Counsel\b|Clinic|Chartered|Group|Company|"
                       r"University|School|Bar\b|Union|Association|Services|Services\b|Consumer)", re.I)
NAME = re.compile(r"^[A-Z][A-Za-z'’\-]+(?: [A-Z]\.?)?(?: [A-Z][A-Za-z'’\-]+){1,3}(?: (?:Jr\.?|Sr\.?|II|III|IV))?$")
CITY = re.compile(r"^(Portland|Salem|Eugene|Bend|Oregon|Medford|Lake Oswego|Hillsboro|Beaverton|Tigard|Seattle|Washington|California|Minnesota|New York|Texas|Colorado)$", re.I)

def text_of(o):
    p = os.path.join(PDF_DIR, f"{o['id']}.pdf"); t = os.path.join(TXT_DIR, f"{o['id']}.txt")
    if not os.path.exists(t):
        try:
            out = subprocess.run(["pdftotext", "-l", "3", "-layout", p, "-"], capture_output=True, text=True, timeout=60).stdout
        except Exception:
            out = ""
        open(t, "w").write(out)
    return open(t).read()

def counsel_block(t):
    body = re.sub(r"\s+", " ", t)
    m = re.search(r"(?:Argued and s|S)ubmitted[^.]*?\d{4}\.(.*?)(?:\bBefore\b|\bPER CURIAM\b|\bOn (?:appellant|respondent)'s petition)", body, re.S)
    if not m:
        m = re.search(r"(?:Argued and s|S)ubmitted[^.]*\.(.*?)(?:\bBefore\b|\bPER CURIAM\b)", body, re.S)
    return m.group(1) if m else ""

def protect_initials(s):
    s = re.sub(r"(?<=\s[A-Z])\.(?=\s[A-Z][a-z])", "․", s)          # Ellen F. Rosenblum
    s = re.sub(r"(?<=\s[A-Z])\.(?=[A-Z]\.)", "․", s)               # J.R. Smith
    s = re.sub(r"(?<=\s[A-Z])\.(?=\s[A-Z]․)", "․", s)
    s = re.sub(r"\b(Jr|Sr|Dept|Inc|Co|Mr|Ms|Dr|St|Hon)\.", r"\1․", s)
    s = re.sub(r"\bP\. ?C\.", "P․C․", s); s = re.sub(r"\bL\.L\.[CP]\.", lambda m: m.group(0).replace(".", "․"), s)
    return s

def unprotect(s): return s.replace("․", ".")

def fragments(s):
    s = re.sub(r",?\s+and\s+", ", ", s)
    return [unprotect(f).strip(" .;") for f in s.split(",") if f.strip(" .;")]

def classify(frag):
    if TITLE.match(frag) or GOV.search(frag): return "TITLE"
    if NAME.match(frag) and not FIRM_HINT.search(frag) and not CITY.match(frag): return "NAME"
    if CITY.match(frag): return "CITY"
    return "FIRM"

def parse(block):
    out = []
    block = protect_initials(block)
    for sent in re.split(r"\.\s+(?=[A-Z])", block):
        s = sent.strip()
        if not s: continue
        m = re.match(r"(.+?)\s+(argued the cause|filed the (?:[\w-]+ )*briefs?|waived appearance)\s*(?:for|on behalf of)?\s*(.*)$", s)
        also = re.match(r"(?:Also on|With (?:him|her|them) on|On) the (?:\w+ )*briefs?\s+(?:was|were)\s+(.+)$", s)
        if m:
            people, party = m.group(1), re.sub(r"^and filed the (?:[\w-]+ )*briefs? (?:for|on behalf of) ", "", m.group(3))
        elif also: people, party = also.group(1), ""
        else: continue
        frs = fragments(people)
        kinds = [classify(f) for f in frs]
        # merge consecutive FIRM/CITY fragments into one firm string
        firm_parts = []; names = []; titles = []
        i = 0
        while i < len(frs):
            if kinds[i] == "NAME": names.append(frs[i])
            elif kinds[i] == "TITLE": titles.append(frs[i])
            else:
                j = i
                while j < len(frs) and kinds[j] in ("FIRM", "CITY"): j += 1
                firm_parts.append(", ".join(frs[i:j])); i = j; continue
            i += 1
        firm = firm_parts[0] if firm_parts else ""
        gov = any(GOV.search(t) for t in titles) or bool(GOV.search(firm))
        pd = bool(PD_CONTRACT.search(firm)) or any(PD_CONTRACT.search(t) for t in titles)
        for n in names:
            out.append((n, firm or (titles[0] if titles else ""), unprotect(party).strip(" .")[:40], gov, pd))
    return out

def case_type(name):
    if re.match(r"State (?:of Oregon )?v\.", name): return "criminal"
    if re.search(r"Dept\.? of Human Services|DHS|Matter of [A-Z]\. ?[A-Z]", name): return "juvenile"
    if re.search(r"Board of Parole|Dept\.? of Corrections|Habeas|Post-Conviction|v\. (?:Cain|Kelly|Peters|Reyes|Brown|Laney|Highberger|Washburn)\b", name): return "post-conviction/parole"
    if re.search(r"SAIF|Workers'? Comp|Compensation", name): return "workers comp"
    if re.search(r"Employment Dept|Land Use|LUBA|Public Utility|Dept\.? of|Board of|Commission|City of|County", name): return "agency/government"
    return "civil"

rows = []
for r in results:
    for o in r["opinions"]:
        if not os.path.exists(os.path.join(PDF_DIR, f"{o['id']}.pdf")): continue
        for name, firm, party, gov, pd in parse(counsel_block(text_of(o))):
            rows.append({"attorney": name, "firm": firm, "sector": "gov" if gov else ("pd-contract" if pd else "private"),
                         "party": party, "type": case_type(r["caseName"]), "case": r["caseName"],
                         "court": r["court_id"], "date": r["dateFiled"],
                         "url": "https://www.courtlistener.com" + r["absolute_url"]})

with open(os.path.join(HERE, "or_counsel_rows.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)

def top(sector, n=60):
    sub = [x for x in rows if x["sector"] == sector]
    c = collections.Counter(x["attorney"] for x in sub)
    info = {}
    for x in sub:
        d = info.setdefault(x["attorney"], {"firm": collections.Counter(), "type": collections.Counter(), "sc": 0})
        if x["firm"]: d["firm"][x["firm"]] += 1
        d["type"][x["type"]] += 1
        if x["court"] == "or": d["sc"] += 1
    print(f"\n=== {sector.upper()} attorneys: appearances in written opinions, {len(sub)} total ===")
    print(f"{'n':>4}  {'SC':>2}  {'attorney':30s} {'firm/org':42s} case mix")
    for a, k in c.most_common(n):
        d = info[a]; firm = d["firm"].most_common(1)[0][0] if d["firm"] else ""
        mix = ", ".join(f"{t} {m}" for t, m in d["type"].most_common(3))
        print(f"{k:4d}  {d['sc']:2d}  {a:30s} {firm[:42]:42s} {mix}")

print(f"{len(rows)} counsel appearances parsed from {sum(1 for r in results for o in r['opinions'] if os.path.exists(os.path.join(PDF_DIR, f'{o[chr(105)+chr(100)]}.pdf')))} opinions")
print("sector totals:", collections.Counter(x["sector"] for x in rows))
print("case types (all rows):", collections.Counter(x["type"] for x in rows))
top("private", 70)
print("\n=== PRIVATE firms/orgs ===")
fc = collections.Counter(x["firm"] for x in rows if x["sector"] == "private" and x["firm"] and not TITLE.match(x["firm"]))
for f_, n in fc.most_common(45): print(f"{n:4d}  {f_[:80]}")
top("pd-contract", 15)
top("gov", 12)
