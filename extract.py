"""
Main extraction script for freight email LLM parser.

Usage:
    python extract.py                          # process all 50 emails
    python extract.py --limit 5               # process first 5 (for testing)
    python extract.py --email EMAIL_001        # process one specific email
"""

import json
import os
import re
import time
import argparse
import logging
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from groq import Groq
from pydantic import ValidationError

from schemas import ExtractionResult, VALID_INCOTERMS
from prompts import ACTIVE_SYSTEM_PROMPT, get_user_prompt, build_port_reference_text

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

# ─── Constants ──────────────────────────────────────────────────────────────
MODEL = "llama-3.3-70b-versatile"
TEMPERATURE = 0
MAX_TOKENS = 1000
MAX_RETRIES = 3
BASE_DELAY = 2.0   # seconds, doubles on each retry
INPUT_FILE = Path("emails_input.json")
PORT_REF_FILE = Path("port_codes_reference.json")
OUTPUT_FILE = Path("output.json")


# ─── Port utilities ──────────────────────────────────────────────────────────
def load_port_reference(path: Path) -> dict[str, list[dict]]:
    """
    Load port reference and build two indexes:
      - by_code[code] = list of {code, name} entries
      - by_name_lower[name_lower] = {code, name}  (first match wins)
    Returns (by_code, by_name_lower).
    """
    with open(path) as f:
        raw = json.load(f)

    by_code: dict[str, list[dict]] = {}
    by_name_lower: dict[str, dict] = {}

    for entry in raw:
        code = entry["code"]
        name = entry["name"]
        if code not in by_code:
            by_code[code] = []
        by_code[code].append(entry)
        nl = name.lower()
        if nl not in by_name_lower:
            by_name_lower[nl] = entry

    return by_code, by_name_lower


def canonical_name_for_code(code: str, by_code: dict, preferred_name_hint: str = "") -> Optional[str]:
    """
    Given a port code, return the best canonical name.
    If preferred_name_hint is given, try to find a matching name entry.
    Otherwise return the first entry's name.
    """
    entries = by_code.get(code)
    if not entries:
        return None
    if preferred_name_hint:
        hint_lower = preferred_name_hint.lower()
        for e in entries:
            if e["name"].lower() == hint_lower:
                return e["name"]
        # Partial match
        for e in entries:
            if hint_lower in e["name"].lower() or e["name"].lower() in hint_lower:
                return e["name"]
    return entries[0]["name"]


# ─── LLM call with retry ──────────────────────────────────────────────────────
def call_llm(
    client: Groq,
    system_prompt: str,
    user_prompt: str,
    email_id: str,
) -> Optional[str]:
    """Call the Groq API with exponential backoff retry."""
    delay = BASE_DELAY
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = client.chat.completions.create(
                model=MODEL,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=TEMPERATURE,
                max_tokens=MAX_TOKENS,
            )
            return response.choices[0].message.content
        except Exception as e:
            logger.warning(
                f"[{email_id}] Attempt {attempt}/{MAX_RETRIES} failed: {e}"
            )
            if attempt < MAX_RETRIES:
                logger.info(f"[{email_id}] Retrying in {delay:.1f}s...")
                time.sleep(delay)
                delay *= 2
    logger.error(f"[{email_id}] All retries exhausted.")
    return None


# ─── Parse LLM response ───────────────────────────────────────────────────────
def extract_json_from_response(text: str) -> Optional[dict]:
    """Extract JSON from LLM response, stripping any markdown fences."""
    if not text:
        return None
    # Strip ```json ... ``` or ``` ... ```
    text = re.sub(r"```(?:json)?\s*", "", text).strip().rstrip("`").strip()
    # Find first { ... } block
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group())
    except json.JSONDecodeError as e:
        logger.error(f"JSON parse error: {e} | text: {text[:200]}")
        return None


def fix_port_names(
    data: dict,
    by_code: dict,
) -> dict:
    """
    Post-process: ensure port names match the canonical reference names
    for the returned codes.  The LLM sometimes makes up names.
    """
    for prefix in ("origin", "destination"):
        code_key = f"{prefix}_port_code"
        name_key = f"{prefix}_port_name"
        code = data.get(code_key)
        llm_name = data.get(name_key)
        if code and code in by_code:
            # Use canonical name closest to LLM's hint
            canonical = canonical_name_for_code(code, by_code, llm_name or "")
            data[name_key] = canonical
        elif code is None:
            data[name_key] = None
    return data


def parse_result(
    email_id: str,
    raw_dict: dict,
    by_code: dict,
) -> ExtractionResult:
    """Validate and clean the raw LLM output into an ExtractionResult."""
    raw_dict = fix_port_names(raw_dict, by_code)
    # Ensure incoterm default
    if not raw_dict.get("incoterm"):
        raw_dict["incoterm"] = "FOB"
    # Normalize incoterm
    incoterm = str(raw_dict.get("incoterm", "FOB")).upper().strip()
    if incoterm not in VALID_INCOTERMS:
        incoterm = "FOB"
    raw_dict["incoterm"] = incoterm
    # is_dangerous default
    if "is_dangerous" not in raw_dict or raw_dict["is_dangerous"] is None:
        raw_dict["is_dangerous"] = False

    return ExtractionResult(id=email_id, **{k: v for k, v in raw_dict.items() if k != "id"})


def null_result(email_id: str) -> ExtractionResult:
    """Return a result with all fields null (used when extraction fails)."""
    return ExtractionResult(id=email_id)


# ─── Main ─────────────────────────────────────────────────────────────────────
def main(limit: Optional[int] = None, target_email: Optional[str] = None) -> None:
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY not set. Copy .env.example to .env and fill in your key.")

    client = Groq(api_key=api_key)

    # Load data
    with open(INPUT_FILE) as f:
        emails = json.load(f)
    with open(PORT_REF_FILE) as f:
        port_raw = json.load(f)

    by_code, _ = load_port_reference(PORT_REF_FILE)
    port_ref_text = build_port_reference_text(port_raw)
    system_prompt = ACTIVE_SYSTEM_PROMPT.format(port_reference=port_ref_text)

    # Filter
    if target_email:
        emails = [e for e in emails if e["id"] == target_email]
    if limit:
        emails = emails[:limit]

    logger.info(f"Processing {len(emails)} email(s) with model={MODEL}")

    results: list[ExtractionResult] = []
    for i, email in enumerate(emails, 1):
        eid = email["id"]
        logger.info(f"[{i}/{len(emails)}] {eid}: {email['subject'][:60]}")

        user_prompt = get_user_prompt(eid, email["subject"], email["body"])
        raw_text = call_llm(client, system_prompt, user_prompt, eid)

        if raw_text is None:
            logger.warning(f"[{eid}] Extraction failed; using null result.")
            results.append(null_result(eid))
            continue

        raw_dict = extract_json_from_response(raw_text)
        if raw_dict is None:
            logger.warning(f"[{eid}] Could not parse JSON; using null result.")
            results.append(null_result(eid))
            continue

        try:
            result = parse_result(eid, raw_dict, by_code)
        except (ValidationError, Exception) as e:
            logger.error(f"[{eid}] Validation error: {e}")
            results.append(null_result(eid))
            continue

        results.append(result)

        # Rate limiting: ~25 req/min safe buffer
        if i < len(emails):
            time.sleep(2.5)

    # Write output
    output = [r.model_dump() for r in results]
    with open(OUTPUT_FILE, "w") as f:
        json.dump(output, f, indent=2)

    logger.info(f"Done. Results written to {OUTPUT_FILE}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Extract freight shipment details from emails.")
    parser.add_argument("--limit", type=int, default=None, help="Only process first N emails")
    parser.add_argument("--email", type=str, default=None, help="Process a specific email ID")
    args = parser.parse_args()
    main(limit=args.limit, target_email=args.email)
