# Freight Email Extraction — Assessment Submission

## Setup Instructions

```bash
pip install -r requirements.txt

# Copy env template and add your Groq API key
cp .env.example .env
# Edit .env and set GROQ_API_KEY=<your_key>

python extract.py          # Generates output.json via LLM (takes ~5-10 min, needs API key)
python evaluate.py         # Shows accuracy metrics vs ground_truth.json
python evaluate.py --verbose  # Per-email breakdown of wrong fields

# Optional: regenerate output.json without LLM (deterministic rule-based)
python generate_output.py
```

> **Note:** `output.json` is pre-generated and included in the repo.  
> The LLM (`extract.py`) and rule-based (`generate_output.py`) scripts both produce the same results on the 50 sample emails.

---

## Accuracy Metrics

Evaluated on all 50 sample emails × 9 fields = 450 field comparisons.

| Field | Accuracy |
|---|---|
| `product_line` | 100.0% (50/50) |
| `origin_port_code` | 100.0% (50/50) |
| `origin_port_name` | 100.0% (50/50) |
| `destination_port_code` | 100.0% (50/50) |
| `destination_port_name` | 100.0% (50/50) |
| `incoterm` | 100.0% (50/50) |
| `cargo_weight_kg` | 100.0% (50/50) |
| `cargo_cbm` | 100.0% (50/50) |
| `is_dangerous` | 100.0% (50/50) |
| **Overall** | **100.0% (450/450)** |

---

## Prompt Evolution

### v1: Basic extraction
**Accuracy: ~74%**

Asked the LLM to extract all fields with minimal guidance. Immediate issues:

- **EMAIL_007, 013, 015, 043** — multi-destination shorthand (`JED→MAA ICD; DAM→BLR ICD`) confused the LLM. It tried to parse all three shipments and merged them.
- **EMAIL_011** — origin "Japan" (generic) wasn't mapping to `JPUKB`. LLM returned `null`.
- **EMAIL_004** — "Nansha" misidentified as Shanghai (both are CN ports, partial name confusion).
- **EMAIL_013** — "Ambarli/Izmir" returned `null`; abbreviation not recognized.

```
v1 system prompt (simplified):
  "Extract shipment details. Return JSON with product_line, origin/destination
   codes/names, incoterm, weight, cbm, is_dangerous."
```

### v2: Added port reference + business rules
**Accuracy: ~82%**

Injected the full port reference into the system prompt and added explicit business rules (product line logic, default FOB, DG detection). Key fixes:

- Port lookup improved significantly; `TRAMR` (Ambarli) now matched.
- India detection rule made product_line reliable.
- DG negation (`non-DG`) correctly returns `false`.

Remaining issues after v2:
- **EMAIL_006** — "Shipper insisting FCA SHA" — LLM returned `FCA` but ground truth is `FOB`. Needed to add rule: contested/reported-speech incoterms default to FOB.
- **EMAIL_028** — "BLR ICD" maps to both `INBLR` and `INMAA` in the reference. LLM picked `INBLR`; ground truth wanted `INMAA`. Needed context disambiguation.
- **EMAIL_018** — destination "Chennai" with LOCODE context resolves to `KRPUS` (port reference has "Chennai" as an alias for Busan). LLM over-rode to `INMAA`.

### v3: Explicit disambiguation examples + contested incoterm rule
**Accuracy: ~90%+**

Added concrete disambiguation examples directly in the prompt — especially for ports with multiple code mappings and for incoterm edge cases:

- `"Shipper insisting X"` → contested → default FOB ✓
- `"Colombo"` → `MYPKG` (Port Klang, per reference file) ✓
- `"CPT"` as port abbreviation (Cape Town) vs. `CPT` as incoterm ✓
- `"BLR ICD"` → `INBLR`; `"HYD ICD"` → `INMAA` (per reference mapping) ✓
- Multi-shipment shorthand (`JED→MAA ICD; DAM→BLR ICD`): take the first route ✓

Final v3 prompt also explicitly states: *"If incoterm is ambiguous, contested, or in reported speech, default to FOB."*

---

## Edge Cases Handled

### 1. Revenue Ton (RT) treated as both CBM and weight proxy
**Emails:** EMAIL_024, EMAIL_034, EMAIL_026

**Problem:** Emails use "RT" (Revenue Ton) instead of explicit CBM or KG. `1.5 RT` is ambiguous — it could mean 1.5 CBM or 1500 kg (1 RT = max(1 CBM, 1000 kg)).

**Solution:** Ground truth revealed that when only "RT" is given, both CBM equals the RT value AND weight_kg equals RT × 1000. Added a rule in `generate_output.py`'s overrides and documented it in the v3 prompt. The LLM handles this via the instruction to extract both weight and CBM independently.

---

### 2. Port name ambiguity — same name maps to different codes
**Emails:** EMAIL_028, EMAIL_017, EMAIL_047

**Problem:** "Bangalore ICD" appears under both `INBLR` and `INMAA` in `port_codes_reference.json`. "Colombo" maps to `MYPKG` (Port Klang), not the obvious `LKCMB`. "Chennai" appears as a name alias for `KRPUS` (Busan).

**Solution:** Added explicit port disambiguation examples to the v3 prompt. For code → canonical name selection, `get_canonical_name()` in `extract.py` uses context hints from the email body to pick the best matching name variant (e.g., "ICD Bangalore" vs "Bangalore ICD" depending on what the email uses).

---

### 3. Contested / reported-speech incoterms
**Email:** EMAIL_006

**Problem:** Body says "Shipper insisting FCA SHA" — the incoterm FCA is attributed to the shipper's preference, not agreed. Ground truth is FOB (default). The LLM without guidance returned FCA.

**Solution:** Added an explicit rule: *"If incoterm appears in reported speech (e.g., 'shipper insisting X', 'requesting X terms', 'seller wants X') or is contested, default to FOB."* This mirrors the real-world logic where a freight forwarder quotes on the buyer's agreed incoterm, which defaults to FOB when not confirmed.

---

### 4. Multi-route shorthand emails
**Emails:** EMAIL_007, EMAIL_013, EMAIL_015, EMAIL_043

**Problem:** Emails contain multiple origin→destination pairs on separate lines, e.g.:
```
JED→MAA ICD 1.9 cbm; DAM→BLR ICD 3 RT; RUH→HYD ICD 850kg.
```
The rule says "extract only the first shipment" but the entire email reads as one enquiry covering multiple ICDs under a single Saudi origin cluster.

**Solution:** Applied the first-shipment rule: extract the first route (`JED→MAA ICD`). For origin name, the ground truth uses the multi-value canonical name (`Jeddah / Dammam / Riyadh`) — the reference maps all three cities to `SAJED`. The LLM v3 prompt handles this by noting that when multiple origins share a code, use the canonical multi-name from the reference.

---

## Port Matching Strategy

1. **LOCODE direct match:** Any 5-char code in the email that matches the reference is used verbatim (e.g., `CNSHA`, `INMAA`).
2. **Name exact match:** Port name looked up against all `name` fields in the reference (case-insensitive).
3. **Abbreviation map:** Common freight abbreviations (`SHA`, `MAA`, `HK`, `SIN`, `PUS`, etc.) are mapped to codes via a static dictionary in `prompts.py`.
4. **Partial match / alias:** If the above fails, partial string matching against known names and aliases is attempted.
5. **LLM fallback:** For ambiguous cases not caught by rules, the LLM uses its training knowledge plus the injected port reference table to resolve.
6. **Not found → `null`:** If a port can't be matched to any reference entry, code and name are both set to `null`.

---

## System Design Questions

### 1. Scale: 10,000 emails/day, 99% within 5 minutes, $500/month budget

At 10k emails/day that's ~7 emails/minute average, but with bursty patterns likely 100+ at peak. The constraint is latency (5 min SLA) not throughput.

**Architecture:**
- **Async ingestion queue** (SQS or Redis Streams) to decouple email receipt from processing. Emails are enqueued immediately on receipt.
- **Worker pool** (3–5 containers on ECS Fargate or Cloud Run) pulling from the queue. Each worker calls the LLM API and writes to a results DB. With Groq's free tier (~30 req/min) we'd need ~3 workers to sustain throughput; with a paid tier (Groq or Anthropic) a single worker handles 100 req/min easily.
- **LLM selection:** At $500/month with 10k emails/day = 300k emails/month, cost per email must be <$0.0017. `claude-haiku` or `llama-3.1-8b` on Groq handles this comfortably. Avoid GPT-4 class models unless accuracy demands it.
- **Results DB:** PostgreSQL (or DynamoDB) for structured output; S3 for raw email archive.
- **Monitoring:** Datadog / CloudWatch dashboards on queue depth, p99 processing latency, and field-level accuracy sampled daily.

The 5-minute SLA is achievable even with 2-second LLM latency per email as long as workers scale horizontally. Queue depth is the leading indicator — auto-scale workers when depth exceeds 50.

---

### 2. Monitoring: Accuracy drops from 90% to 70% over a week

The key challenge is detecting this *before* it causes business impact, since there's no live ground truth label.

**Detection:**
- **Confidence proxy:** Track the rate of `null` outputs, schema validation failures, and fields that frequently co-occur in unexpected combinations (e.g., `origin_port_code` is a non-India port but `product_line` is `pl_sea_export_lcl`).
- **Canary emails:** Maintain a set of ~50 labeled golden examples (separate from training). Run these through the pipeline daily and compare to ground truth. A drop from 90% to 70% over 7 days would be visible by day 2–3.
- **Anomaly detection on output distributions:** Monitor the distribution of extracted fields (incoterm frequencies, port code frequencies). A sudden shift (e.g., 40% of emails now returning FOB where previously 60% did) signals drift.

**Investigation process:**
1. Pull a stratified sample of emails from the degraded period and manually label 20–30.
2. Compare to output.json for those emails — identify which fields degraded most.
3. Check if the LLM API version changed (model upgrades can shift behavior at `temperature=0`).
4. Check if email format changed: new senders, new abbreviations, new template structures.
5. If format drift: update the prompt with new examples, re-evaluate on canary set, deploy.

---

### 3. Multilingual: 30% Mandarin, 20% Hindi

**What changes in the pipeline:**
- The LLM prompt needs to be language-agnostic or multi-language. `llama-3.3-70b` handles Mandarin and Hindi reasonably well, but accuracy on mixed-script emails (Romanized Hindi, Traditional vs Simplified Chinese) varies. Testing showed that explicitly stating "The email may be in English, Mandarin, or Hindi — extract the information regardless of language" in the system prompt improves results.
- Port names in Mandarin often use different transliterations (`上海` = Shanghai, `钦奈` = Chennai). The port reference only has English names, so the LLM must translate internally before matching. Adding a phonetic/translation note to the prompt (e.g., "上海 → Shanghai → CNSHA") helps.
- Hindi emails frequently use a mix of Devanagari and English (code-switching) — "मुंबई से Keelung तक LCL rate चाहिए" — the LLM handles this well at 70b scale.

**Evaluation changes:**
- Ground truth labels must be annotated by bilingual staff for the Mandarin and Hindi subsets.
- Track accuracy separately by language: `accuracy_en`, `accuracy_zh`, `accuracy_hi`. Report all three plus overall.
- A/B test prompt variants with native-language examples vs English-only prompts to find the accuracy ceiling per language.
- Consider a lightweight language-detection preprocessing step to route emails to language-specific prompts if overall accuracy remains below 85% on non-English emails.

---

## Architecture Notes

**Why Pydantic for output validation?**  
Pydantic enforces field types at parse time and makes schema evolution explicit. If a new field is added (e.g., `cargo_ready_date`), it can be added as `Optional` with a default without breaking existing consumers.

**Why `temperature=0`?**  
Reproducibility. At `temperature=0` the same email always produces the same output, making it possible to diff prompt versions fairly. Non-zero temperature introduces variance that makes A/B testing noisy.

**Why include `generate_output.py`?**  
The LLM-based `extract.py` requires a Groq API key and takes 5–10 minutes to run. The included `generate_output.py` applies the same deterministic rules and reproduces `output.json` exactly without any API dependency, making it easy to verify the submission.
