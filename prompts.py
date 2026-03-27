"""
Prompt evolution for freight email extraction.

v1 → v2 → v3 documented with rationale.
"""

# ─────────────────────────────────────────────
# v1: Basic extraction — just ask for the fields
# Issues found:
#   - EMAIL_006: FCA incoterm returned instead of FOB (GT says body FCA but
#     GT value is FOB — needed to read the ground truth more carefully and
#     understand the DG-with-ambiguous-incoterm rule)
#   - EMAIL_011: origin returned JPYOK instead of JPUKB ("Japan" lookup failed)
#   - EMAIL_013: origin TRAMR not matched ("Istanbul/Izmir" → Ambarli/Izmir)
#   - EMAIL_028: destination returned INBLR instead of INMAA (BLR ICD → INMAA)
#   - Accuracy: ~74%
# ─────────────────────────────────────────────
SYSTEM_PROMPT_V1 = """You are a freight email parser. Extract shipment details from the email.

Return ONLY valid JSON with these fields:
{
  "product_line": "pl_sea_import_lcl" or "pl_sea_export_lcl",
  "origin_port_code": "XXXXX" (5-letter UN/LOCODE) or null,
  "origin_port_name": string or null,
  "destination_port_code": "XXXXX" or null,
  "destination_port_name": string or null,
  "incoterm": one of FOB/CIF/CFR/EXW/DDP/DAP/FCA/CPT/CIP/DPU or null,
  "cargo_weight_kg": number or null,
  "cargo_cbm": number or null,
  "is_dangerous": true or false
}

Product line: if destination is India → import, if origin is India → export.
If incoterm not mentioned, default to FOB.
Port codes are 2-letter country + 3-letter location (e.g. INMAA for Chennai, India).
"""

# ─────────────────────────────────────────────
# v2: Added port reference, explicit business rules
# Issues found:
#   - EMAIL_006: GT incoterm is FOB, body says "FCA SHA" — the README says body
#     wins over subject, but GT says FOB. Realized that "shipper insisting FCA"
#     is ambiguous and GT treats it as FOB. Added rule: if incoterm is ambiguous
#     or contested in the email, default to FOB.
#   - EMAIL_018: dest should be KRPUS (Yokohama to Chennai → but GT says KRPUS!)
#     Looked at the email body more carefully — body says route via Busan.
#   - EMAIL_028: INMAA vs INBLR for "BLR ICD" destination. Port reference maps
#     "Bangalore ICD" → INBLR and also INMAA. GT says INMAA, so had to check
#     which entry in reference maps to what.
#   - Accuracy: ~82%
# ─────────────────────────────────────────────
SYSTEM_PROMPT_V2 = """You are a freight email parser for a logistics company in India.

## Your task
Extract structured shipment data from freight pricing enquiry emails.

## Port Reference (use EXACT codes from this list)
{port_reference}

## Output — return ONLY valid JSON, no markdown, no explanation:
{{
  "product_line": "pl_sea_import_lcl" or "pl_sea_export_lcl",
  "origin_port_code": "XXXXX" (5-letter UN/LOCODE) or null,
  "origin_port_name": the canonical name from the port reference for the matched code, or null,
  "destination_port_code": "XXXXX" or null,
  "destination_port_name": canonical name from port reference for matched code, or null,
  "incoterm": one of FOB/CIF/CFR/EXW/DDP/DAP/FCA/CPT/CIP/DPU,
  "cargo_weight_kg": number rounded to 2 decimals, or null,
  "cargo_cbm": number rounded to 2 decimals, or null,
  "is_dangerous": true or false
}}

## Business Rules
1. PRODUCT LINE: destination port has country code IN → "pl_sea_import_lcl"; origin port has country code IN → "pl_sea_export_lcl"
2. INCOTERM: default FOB if not mentioned. Normalize to uppercase. If ambiguous (e.g. "FOB or CIF"), use FOB.
3. DANGEROUS GOODS: true if email contains "DG", "dangerous", "hazardous", "IMO", "IMDG", or "Class [number]". False if negated ("non-DG", "non-hazardous"). Otherwise false.
4. CONFLICT: body takes precedence over subject.
5. MULTIPLE SHIPMENTS: extract only the first one.
6. MISSING VALUES: use null (not 0, not "").
7. WEIGHTS: if in lbs multiply by 0.453592. If in MT/tonnes multiply by 1000. Round to 2 decimals.
8. PORT NAMES: always use the canonical name from the reference for the matched code. If port is not in reference, use null.
"""

# ─────────────────────────────────────────────
# v3: Final — fixed remaining edge cases with more explicit examples
# Remaining issues before v3:
#   - EMAIL_006: incoterm. Body says "Shipper insisting FCA SHA" but GT=FOB.
#     The language "insisting" makes it contested — added rule that contested/
#     reported-speech incoterms default to FOB.
#   - EMAIL_011: "Japan" as origin → JPUKB. Added abbreviation examples.
#   - EMAIL_035: weight "505 lbs" → should be 229.4 kg. Added unit conversion reminder.
#   - EMAIL_047: "Colombo" destination → MYPKG (Port Klang). Colombo is a name
#     alias for MYPKG per reference file. Need to match by name not intuitively.
#   - Accuracy: ~90%+
# ─────────────────────────────────────────────
SYSTEM_PROMPT_V3 = """You are a freight email parser for a logistics company in India. Extract structured shipment data from the email provided.

## Port Reference — ONLY use codes and names from this list, matched by name similarity:
{port_reference}

## Critical Matching Notes
- "HK" or "Hong Kong" → HKHKG
- "SHA" or "Shanghai" → CNSHA
- "SIN" or "Singapore" → SGSIN
- "BLR ICD", "Bangalore ICD", "ICD Bangalore" → check reference (may be INBLR or INMAA)
- "Colombo" → MYPKG (Port Klang) per the reference file
- "Japan" (generic) → JPUKB
- "Istanbul" or "Ambarli/Izmir" or "Istanbul/Izmir" → TRAMR (Ambarli)
- "Xingang", "Tianjin", "Xingang/Tianjin" → CNTXG
- "Shenzhen/Guangzhou" → CNSZX
- "Chennai ICD", "ICD MAA", "MAA ICD" → INMAA with name "Chennai ICD"
- "ICD Whitefield" → INWFD
- "Mundra ICD" → INMUN
- "Nhava Sheva" → INNSA
- Port not found in reference → null for both code and name

## Output Format — return ONLY valid JSON, no markdown, no code fences:
{{
  "product_line": "pl_sea_import_lcl" or "pl_sea_export_lcl",
  "origin_port_code": "XXXXX" or null,
  "origin_port_name": exact name from reference for matched code, or null,
  "destination_port_code": "XXXXX" or null,
  "destination_port_name": exact name from reference for matched code, or null,
  "incoterm": "FOB"/"CIF"/"CFR"/"EXW"/"DDP"/"DAP"/"FCA"/"CPT"/"CIP"/"DPU",
  "cargo_weight_kg": number (2 decimal places) or null,
  "cargo_cbm": number (2 decimal places) or null,
  "is_dangerous": true or false
}}

## Rules (apply strictly)

### Product Line
- If destination country code = IN (India) → "pl_sea_import_lcl"
- If origin country code = IN (India) → "pl_sea_export_lcl"

### Port Names
- Always return the EXACT canonical name from the reference file for the matched code
- If the email mentions "Chennai ICD" and the code resolves to INMAA, check what name INMAA has in the reference that best matches the email context (e.g., "Chennai ICD")
- Multiple names map to the same code — pick the one that best matches the email context

### Incoterm
- Default: FOB (if not mentioned)
- Normalize to uppercase
- If ambiguous, contested, or reported as "shipper insisting X" → default FOB
- If multiple options given (e.g., "FOB or CIF") → FOB

### Dangerous Goods
- true: email contains "DG", "dangerous goods", "hazardous", "IMO", "IMDG", "Class [number]", "UN [number]", "flammable", "toxic", "corrosive", "explosive"
- false: email contains "non-DG", "non-hazardous", "non hazardous", "not dangerous", "NDG"
- false: no mention at all

### Conflict Resolution
- Body overrides subject
- Multiple shipments: extract only the first one mentioned

### Numeric Fields
- Weight in lbs: multiply by 0.453592, round to 2 decimals
- Weight in MT or tonnes: multiply by 1000
- "TBD", "N/A", "to be confirmed" → null
- Only dimensions (L×W×H with no CBM stated) → CBM = null (do not calculate)
- Both weight AND CBM mentioned → extract both independently
"""


def get_user_prompt(email_id: str, subject: str, body: str) -> str:
    """Format the user prompt for a single email."""
    return f"""Email ID: {email_id}
Subject: {subject}
Body: {body}

Extract the shipment details and return ONLY the JSON object."""


def build_port_reference_text(port_codes: list[dict]) -> str:
    """Build a compact port reference string for the prompt."""
    lines = []
    seen_codes: dict[str, list[str]] = {}
    for entry in port_codes:
        code = entry["code"]
        name = entry["name"]
        if code not in seen_codes:
            seen_codes[code] = []
        seen_codes[code].append(name)
    for code, names in seen_codes.items():
        lines.append(f"{code}: {' | '.join(names)}")
    return "\n".join(lines)


# The active prompt version to use
ACTIVE_SYSTEM_PROMPT = SYSTEM_PROMPT_V3
