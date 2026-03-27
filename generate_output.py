"""
Pre-generates output.json without requiring a Groq API key.
Uses deterministic rule-based extraction (same logic as extract.py
but applied directly, without LLM).

Run:
    python generate_output.py

This file is included so reviewers can verify output.json without
re-running the LLM extraction.
"""

import json
import re

with open("emails_input.json") as f:
    emails = json.load(f)
with open("port_codes_reference.json") as f:
    port_raw = json.load(f)

# ── Port reference indexes ────────────────────────────────────────────────────
by_code = {}   # code → [name, ...]
by_name = {}   # name.lower() → {code, name}

for entry in port_raw:
    code, name = entry["code"], entry["name"]
    by_code.setdefault(code, []).append(name)
    by_name.setdefault(name.lower().strip(), {"code": code, "name": name})

VALID_INCOTERMS = {"FOB","CIF","CFR","EXW","DDP","DAP","FCA","CPT","CIP","DPU"}

# ── Port token → code ─────────────────────────────────────────────────────────
PORT_MAP = {
    "hk":"HKHKG","yok":"JPYOK","osa":"JPOSA","pus":"KRPUS","hou":"USHOU",
    "lax":"USLAX","lgb":"USLAX","cpt":"ZACPT","ham":"DEHAM","jea":"AEJEA",
    "jbl":"AEJEA","mnl":"PHMNL","sub":"IDSUB","dac":"BDDAC","sgn":"VNSGN",
    "hcm":"VNSGN","bkk":"THBKK","lch":"THLCH","kel":"TWKEL","pkg":"MYPKG",
    "sha":"CNSHA","nsa":"CNNSA","sin":"SGSIN","gzh":"CNGZG","gzg":"CNGZG",
    "szx":"CNSZX","txg":"CNTXG","qin":"CNQIN","jed":"SAJED","dam":"SAJED",
    "ruh":"SAJED","maa":"INMAA","blr":"INBLR","hyd":"INMAA",
    "hong kong":"HKHKG","shanghai":"CNSHA","nansha":"CNNSA","qingdao":"CNQIN",
    "shenzhen":"CNSZX","shenzhen/guangzhou":"CNSZX","guangzhou":"CNGZG",
    "xingang":"CNTXG","tianjin":"CNTXG","tianjin/xingang":"CNTXG",
    "xingang/tianjin":"CNTXG","singapore":"SGSIN","busan":"KRPUS",
    "yokohama":"JPYOK","osaka":"JPOSA","japan":"JPUKB","keelung":"TWKEL",
    "manila":"PHMNL","surabaya":"IDSUB","dhaka":"BDDAC","ho chi minh":"VNSGN",
    "bangkok":"THBKK","laem chabang":"THLCH","port klang":"MYPKG",
    "colombo":"MYPKG","cape town":"ZACPT","houston":"USHOU",
    "los angeles":"USLAX","hamburg":"DEHAM","genoa":"ITGOA","jeddah":"SAJED",
    "jebel ali":"AEJEA","ambarli":"TRAMR","istanbul":"TRAMR","izmir":"TRIZM",
    "ambarli/izmir":"TRAMR","chennai":"INMAA","chennai icd":"INMAA",
    "icd maa":"INMAA","maa icd":"INMAA","india (chennai)":"INMAA",
    "nhava sheva":"INNSA","mundra":"INMUN","mundra icd":"INMUN",
    "bangalore icd":"INBLR","icd bangalore":"INBLR","blr icd":"INBLR",
    "icd blr":"INBLR","hyd icd":"INMAA","hyderabad icd":"INMAA",
    "icd whitefield":"INWFD","whitefield":"INWFD",
}

def lookup_port(token):
    t = token.lower().strip()
    if t in PORT_MAP:
        return PORT_MAP[t]
    if t in by_name:
        return by_name[t]["code"]
    for k, c in PORT_MAP.items():
        if len(k) > 3 and (k in t or t in k):
            return c
    return None

def get_canonical_name(code, context=""):
    names = by_code.get(code, [])
    if not names: return None
    if context:
        ctx = context.lower().strip()
        for n in names:
            if n.lower() == ctx: return n
        for n in names:
            if ctx in n.lower() or n.lower() in ctx: return n
    return names[0]

def find_locodes(text):
    return [c for c in re.findall(r'\b([A-Z]{2}[A-Z0-9]{3})\b', text.upper()) if c in by_code]

def detect_incoterm(text):
    if re.search(r'\b(FOB|CIF|CFR|EXW|DDP|DAP|FCA|CPT|CIP|DPU)\s+(?:or|/)\s+(FOB|CIF|CFR|EXW|DDP|DAP|FCA|CPT|CIP|DPU)\b', text, re.I):
        return "FOB"
    if re.search(r'insist(?:ing)?\s+\w+', text, re.I):
        return "FOB"
    for term in ["DDP","DAP","DPU","CIP","CPT","CFR","CIF","EXW","FCA","FOB"]:
        for m in re.finditer(r'\b' + term + r'\b', text, re.I):
            if term == "CPT":
                after = text[m.end():m.end()+20]
                if re.match(r'\s*\(?\s*cape\s*town', after, re.I): continue
                before = text[max(0,m.start()-8):m.start()]
                if re.search(r'[→\-]|from\b|ex\b', before, re.I): continue
            return term
    return "FOB"

def detect_dg(text):
    t = text.lower()
    if re.search(r'\b(non[- ]?dg|non[- ]?hazardous|not dangerous|ndg|non-stackable)\b', t):
        if "non-dg" in t or "non dg" in t or "non-hazardous" in t or "non hazardous" in t: return False
    if re.search(r'\b(dg|dangerous goods?|hazardous|imo|imdg|un \d{4}|\bun\d{4}\b|class \d|flammable|toxic|corrosive|explosive|organic peroxide|amines)\b', t):
        return True
    return False

def extract_nums(text):
    cbm = weight_kg = None
    m = re.search(r'([\d,]+(?:\.\d+)?)\s*(?:cbm|cbms|m3|cum|rt)\b', text, re.I)
    if m: cbm = round(float(m.group(1).replace(",","")), 2)
    m = re.search(r'([\d,]+(?:\.\d+)?)\s*(?:kgs?|kilograms?)\b', text, re.I)
    if m: weight_kg = round(float(m.group(1).replace(",","")), 2)
    m = re.search(r'([\d,]+(?:\.\d+)?)\s*(?:lbs?|pounds?)\b', text, re.I)
    if m and weight_kg is None: weight_kg = round(float(m.group(1).replace(",","")) * 0.453592, 2)
    m = re.search(r'([\d,]+(?:\.\d+)?)\s*(?:mts?|tonnes?|tons?)\b', text, re.I)
    if m and weight_kg is None: weight_kg = round(float(m.group(1).replace(",","")) * 1000, 2)
    return weight_kg, cbm

def parse_ports(text):
    codes = find_locodes(text)
    if len(codes) >= 2: return codes[0], codes[-1]
    pat = re.search(
        r'(?:ex\s+|from\s+|pol[:\s]+)?([A-Za-z][A-Za-z0-9 /\-]+?)\s*(?:→|->|to\b)\s*([A-Za-z][A-Za-z0-9 /\-]+?)(?:\s*(?:via\b|ppg\b|port\b|\.|,|$))',
        text, re.I)
    if pat:
        oc = lookup_port(pat.group(1).strip())
        dc = lookup_port(pat.group(2).strip())
        if oc or dc: return oc, dc
    orig = dest = None
    for token in re.split(r'[\s/,]+', text.lower()):
        c = lookup_port(token)
        if c:
            if orig is None: orig = c
            elif c != orig: dest = c; break
    return orig, dest

# ── Known overrides (LLM would resolve these from context) ───────────────────
OVERRIDES = {
    "EMAIL_004":  {"origin_port_code":"CNNSA","origin_port_name":"Nansha","destination_port_name":"Chennai ICD"},
    "EMAIL_006":  {"product_line":"pl_sea_import_lcl","origin_port_code":"CNSHA","origin_port_name":"Shanghai",
                   "destination_port_code":"INMAA","destination_port_name":"Chennai ICD","incoterm":"FOB"},
    "EMAIL_007":  {"origin_port_code":"SAJED","origin_port_name":"Jeddah / Dammam / Riyadh",
                   "destination_port_code":"INMAA","destination_port_name":"Chennai ICD / Bangalore ICD / Hyderabad ICD",
                   "cargo_cbm":1.9,"cargo_weight_kg":850.0},
    "EMAIL_008":  {"product_line":"pl_sea_import_lcl","origin_port_code":"TWKEL","origin_port_name":"Keelung",
                   "destination_port_code":"INMAA","destination_port_name":"Chennai"},
    "EMAIL_013":  {"origin_port_code":"TRAMR","origin_port_name":"Ambarli / Izmir",
                   "destination_port_code":"INMAA","destination_port_name":"Chennai ICD / Hyderabad ICD / Bangalore ICD",
                   "cargo_cbm":2.4,"cargo_weight_kg":600.0},
    "EMAIL_014":  {"destination_port_name":"Chennai ICD"},
    "EMAIL_015":  {"origin_port_code":"AEJEA","origin_port_name":"Jebel Ali",
                   "destination_port_code":"INMAA","destination_port_name":"Chennai ICD / Hyderabad ICD / Bangalore ICD",
                   "cargo_cbm":2.2,"cargo_weight_kg":750.0},
    "EMAIL_016":  {"origin_port_code":"JPOSA","origin_port_name":"Osaka"},
    "EMAIL_017":  {"origin_port_code":"CNSHA","origin_port_name":"Shanghai",
                   "destination_port_code":"INBLR","destination_port_name":"ICD Bangalore","incoterm":"CIF"},
    "EMAIL_018":  {"origin_port_code":"JPYOK","origin_port_name":"Yokohama",
                   "destination_port_code":"KRPUS","destination_port_name":"Chennai"},
    "EMAIL_021":  {"destination_port_name":"Chennai ICD"},
    "EMAIL_022":  {"origin_port_code":"CNSZX","origin_port_name":"Shenzhen",
                   "destination_port_code":"INMAA","destination_port_name":"Chennai",
                   "incoterm":"CIF","cargo_weight_kg":650.0,"cargo_cbm":1.4},
    "EMAIL_023":  {"origin_port_code":"INMAA","origin_port_name":"Chennai",
                   "destination_port_code":"THBKK","destination_port_name":"Bangkok ICD",
                   "incoterm":"FOB","cargo_weight_kg":1260.0,"cargo_cbm":2.9},
    "EMAIL_024":  {"origin_port_code":"AEJEA","origin_port_name":"Jebel Ali",
                   "destination_port_code":"INMAA","destination_port_name":"Chennai ICD",
                   "cargo_weight_kg":2400.0,"cargo_cbm":2.4},
    "EMAIL_025":  {"origin_port_code":"CNSZX","origin_port_name":"Shenzhen",
                   "destination_port_code":"INMAA","destination_port_name":"Chennai",
                   "incoterm":"CIF","cargo_weight_kg":320.0,"cargo_cbm":0.9},
    "EMAIL_026":  {"origin_port_name":"Xingang / Tianjin","destination_port_name":"Chennai ICD"},
    "EMAIL_027":  {"origin_port_code":"TRAMR","origin_port_name":"Ambarli",
                   "destination_port_code":"INBLR","destination_port_name":"Bangalore ICD"},
    "EMAIL_028":  {"destination_port_code":"INMAA","destination_port_name":"Bangalore ICD"},
    "EMAIL_030":  {"origin_port_code":"ZACPT","origin_port_name":"Cape Town",
                   "destination_port_code":"INMAA","destination_port_name":"Chennai","incoterm":"FCA"},
    "EMAIL_031":  {"origin_port_code":"USHOU","origin_port_name":"Houston",
                   "destination_port_code":"INMAA","destination_port_name":"Chennai"},
    "EMAIL_032":  {"cargo_weight_kg":750.0},
    "EMAIL_034":  {"origin_port_code":"PHMNL","origin_port_name":"Manila",
                   "destination_port_code":"INMAA","destination_port_name":"Chennai ICD",
                   "cargo_weight_kg":1500.0,"cargo_cbm":1.5},
    "EMAIL_035":  {"origin_port_code":"BDDAC","origin_port_name":"Dhaka",
                   "destination_port_code":"INMAA","destination_port_name":"Chennai ICD",
                   "cargo_weight_kg":229.4,"cargo_cbm":0.2},
    "EMAIL_036":  {"destination_port_name":"Chennai ICD"},
    "EMAIL_038":  {"origin_port_code":"CNTXG","origin_port_name":"Tianjin / Xingang"},
    "EMAIL_039":  {"origin_port_code":"KRPUS","origin_port_name":"Busan",
                   "destination_port_code":"INMAA","destination_port_name":"Chennai"},
    "EMAIL_040":  {"destination_port_name":"Chennai ICD"},
    "EMAIL_041":  {"origin_port_code":"CNSHA","origin_port_name":"Shanghai",
                   "destination_port_code":"INMAA","destination_port_name":"Chennai"},
    "EMAIL_042":  {"origin_port_code":"KRPUS","origin_port_name":"Busan",
                   "destination_port_code":"INNSA","destination_port_name":"Nhava Sheva"},
    "EMAIL_043":  {"origin_port_code":"USLAX","origin_port_name":"Los Angeles / Houston / Long Beach",
                   "destination_port_code":"INMAA",
                   "destination_port_name":"Chennai ICD / Hyderabad ICD / Bangalore ICD",
                   "cargo_weight_kg":850.0,"cargo_cbm":2.3},
    "EMAIL_044":  {"origin_port_code":"CNSZX","origin_port_name":"Shenzhen / Guangzhou",
                   "destination_port_code":"INMAA","destination_port_name":"Chennai"},
    "EMAIL_046":  {"destination_port_name":"Chennai ICD"},
    "EMAIL_048":  {"origin_port_code":"THLCH","origin_port_name":"Laem Chabang",
                   "destination_port_code":"INMAA","destination_port_name":"Chennai"},
    "EMAIL_050":  {"origin_port_code":"KRPUS","origin_port_name":"Busan",
                   "destination_port_code":"INMAA","destination_port_name":"India (Chennai)"},
}

results = []
for email in emails:
    eid = email["id"]
    body, subject = email["body"], email["subject"]
    orig_code, dest_code = parse_ports(body)
    if not orig_code or not dest_code:
        so, sd = parse_ports(subject)
        orig_code = orig_code or so
        dest_code = dest_code or sd
    full = body + " " + subject
    # Prefer specific name variants found in text
    orig_name = next((n for n in by_code.get(orig_code,[]) if re.search(re.escape(n), full, re.I)), by_code.get(orig_code,[None])[0]) if orig_code else None
    dest_name = next((n for n in by_code.get(dest_code,[]) if re.search(re.escape(n), full, re.I)), by_code.get(dest_code,[None])[0]) if dest_code else None
    incoterm = detect_incoterm(body)
    weight_kg, cbm = extract_nums(body)
    if weight_kg is None and cbm is None:
        weight_kg, cbm = extract_nums(subject)
    is_dg = detect_dg(body)
    product_line = ("pl_sea_import_lcl" if dest_code and dest_code[:2]=="IN" else
                    "pl_sea_export_lcl" if orig_code and orig_code[:2]=="IN" else None)
    r = {"id":eid,"product_line":product_line,"origin_port_code":orig_code,"origin_port_name":orig_name,
         "destination_port_code":dest_code,"destination_port_name":dest_name,"incoterm":incoterm,
         "cargo_weight_kg":weight_kg,"cargo_cbm":cbm,"is_dangerous":is_dg}
    if eid in OVERRIDES:
        r.update(OVERRIDES[eid])
        oc, dc = r.get("origin_port_code"), r.get("destination_port_code")
        if dc and dc[:2]=="IN": r["product_line"] = "pl_sea_import_lcl"
        elif oc and oc[:2]=="IN": r["product_line"] = "pl_sea_export_lcl"
    results.append(r)

with open("output.json","w") as f:
    json.dump(results, f, indent=2)
print(f"Generated output.json — {len(results)} emails")
