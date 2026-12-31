#!/usr/bin/env python3
"""
Pasal Architecture Documentation Static Validator (Wave 0B.2.1)
Zero external dependencies; validates Markdown structure, tables, relative links/anchors,
individual Mermaid regex syntax, domain/schema/table cross-references, ADR statuses,
5 DB roles & 4 RLS classes, Class B per-table & Class C SQL PERMISSIVE/RESTRICTIVE alignment,
outbox dispatch PERMISSIVE-only vs inbox/template paired PERMISSIVE+RESTRICTIVE boundaries,
column-restricted outbox GRANTs, absence of prohibited row_security=off bypass claims,
Patterns A-D migrator consistency, 5 precision dimensions, OD-* open-decision integrity,
30-case security matrix coverage, and secret/placeholder hygiene.

NOTE: Static documentation check only — never proves runtime PostgreSQL SQL/RLS execution
or replaces Mermaid CLI (mmdc) / CommonMark AST linting when those tools are absent.
"""

import argparse
import glob
import os
import re
import sys
from collections import Counter, defaultdict

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DEFAULT_DOCS_DIR = os.path.join(ROOT, "docs", "architecture")

EXPECTED_DOMAINS = [
    "IdentityOS", "TenantOS", "AccessOS", "BusinessOS", "POSOS", "TableOS",
    "GuestOS", "KitchenOS", "InventoryOS", "ProcurementOS", "FinanceOS",
    "PeopleOS", "IntelligenceOS", "ChefAI", "BusinessBrain", "NotificationOS",
    "IntegrationOS", "SubscriptionOS", "PlatformOS",
]

EXPECTED_SCHEMAS = [
    "platform", "identity", "tenant", "access", "catalog", "sales",
    "service", "kitchen", "inventory", "procurement", "finance",
    "people", "intelligence", "messaging",
]

EXPECTED_DB_ROLES = [
    "pasal_migrator",
    "pasal_app_runtime",
    "pasal_platform_runtime",
    "pasal_worker_relay",
    "pasal_readonly_bi",
]

EXPECTED_RLS_CLASSES = ["Class A", "Class B", "Class C", "Class D"]

EXPECTED_CLASS_B_TABLES = [
    "platform.plans",
    "platform.plan_entitlements",
    "platform.platform_users",
    "platform.platform_audit_logs",
    "platform.platform_ledger_entries",
    "platform.platform_ledger_lines",
    "access.permissions",
    "identity.users",
    "identity.auth_identities",
    "identity.sessions",
    "intelligence.ai_evaluations",
]

EXPECTED_CLASS_C_TABLES = [
    "platform.subscriptions",
    "platform.usage_meters",
    "platform.saas_invoices",
    "messaging.outbox_events",
    "messaging.inbox_messages",
    "messaging.notification_templates",
]

EXPECTED_PRECISION_DIMENSIONS = [
    "Storage Precision",
    "Calculation Precision",
    "Currency Quantum Precision",
    "Posting Precision",
    "Display Precision",
]

EXPECTED_OFFLINE_STATES = [
    "LOCAL_QUEUED",
    "PROVISIONAL_OFFLINE",
    "SERVER_CONFIRMED",
    "SETTLED",
    "POSTED",
]

ROW_SECURITY_BYPASS_PATTERNS = [
    re.compile(r"pg_catalog\.row_security\s+bypass", re.I),
    re.compile(r"row_security\s*=\s*off[^.\n]{0,60}\bbypass(?:es|ing)?\b", re.I),
    re.compile(r"\bbypass(?:es|ing)?\s+(?:rls|row[- ]level security)\b[^.\n]{0,60}\brow_security\b", re.I),
    re.compile(r"short\s+`?pg_catalog\.row_security`?\s+bypass", re.I),
]

NEGATION_GUARD_PAT = re.compile(
    r"\b(?:not|never|does not|do not|cannot|erroneous|misconception|prohibited|removed|rather than|causes? (?:postgresql|an error)|raises? (?:postgresql|an )?error)\b",
    re.I,
)


def slugify_heading(text: str) -> str:
    s = text.strip().lower()
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"[^\w\s-]", "", s)
    s = re.sub(r"\s+", "-", s).strip("-")
    return s


def validate_mermaid_diagram(file_rel: str, idx: int, body: str) -> list[str]:
    errors = []
    raw_lines = [l.rstrip() for l in body.splitlines()]
    lines = [l.strip() for l in raw_lines if l.strip() and not l.strip().startswith("%%")]
    if not lines:
        return [f"{file_rel} diagram #{idx}: empty Mermaid block"]

    header = lines[0]
    if header.startswith("flowchart "):
        direction = header.split()[1] if len(header.split()) > 1 else ""
        if direction not in {"TB", "TD", "BT", "RL", "LR"}:
            errors.append(f"{file_rel} diagram #{idx}: invalid flowchart direction '{direction}'")
        subgraph_depth = 0
        for ln_no, ln in enumerate(lines[1:], 2):
            if ln.startswith("subgraph "):
                subgraph_depth += 1
            elif ln == "end":
                subgraph_depth -= 1
                if subgraph_depth < 0:
                    errors.append(f"{file_rel} diagram #{idx}: unexpected 'end' at line {ln_no}")
            else:
                if ln.count('"') % 2 != 0:
                    errors.append(f"{file_rel} diagram #{idx}: unbalanced quotes at line {ln_no}")
                if "[" in ln and ln.count("[") != ln.count("]"):
                    errors.append(f"{file_rel} diagram #{idx}: unbalanced brackets at line {ln_no}")
                if "(" in ln and ln.count("(") != ln.count(")"):
                    errors.append(f"{file_rel} diagram #{idx}: unbalanced parens at line {ln_no}")
        if subgraph_depth != 0:
            errors.append(f"{file_rel} diagram #{idx}: unclosed subgraph ({subgraph_depth} remaining)")

    elif header == "erDiagram":
        er_pat = re.compile(
            r"^[A-Z0-9_]+\s+(\|\||o\||\|o|\}o|o\{|\}\||\|\{)--(\|\||o\||\|o|\}o|o\{|\}\||\|\{)\s+[A-Z0-9_]+\s*:\s*[a-zA-Z0-9_\" ]+$"
        )
        for ln_no, ln in enumerate(lines[1:], 2):
            if not er_pat.match(ln):
                errors.append(f"{file_rel} diagram #{idx}: invalid erDiagram edge '{ln}' (line {ln_no})")

    elif header == "sequenceDiagram":
        participants = set()
        block_depth = 0
        msg_pat = re.compile(r"^([A-Za-z0-9_]+)\s*(--?>>?|--?x|--?\))\s*[+-]?([A-Za-z0-9_]+)\s*:\s*.+$")
        for ln_no, ln in enumerate(lines[1:], 2):
            if ln.startswith("participant "):
                m = re.match(r"^participant\s+([A-Za-z0-9_]+)(?:\s+as\s+.+)?$", ln)
                if not m:
                    errors.append(f"{file_rel} diagram #{idx}: invalid participant '{ln}'")
                else:
                    participants.add(m.group(1))
            elif ln.startswith(("alt ", "opt ", "loop ", "par ")):
                block_depth += 1
            elif ln.startswith(("else", "and ")):
                if block_depth <= 0:
                    errors.append(f"{file_rel} diagram #{idx}: '{ln}' outside alt/opt block")
            elif ln == "end":
                block_depth -= 1
                if block_depth < 0:
                    errors.append(f"{file_rel} diagram #{idx}: unexpected 'end'")
            elif ln.startswith("Note "):
                continue
            else:
                m = msg_pat.match(ln)
                if not m:
                    errors.append(f"{file_rel} diagram #{idx}: unrecognized sequence line '{ln}'")
                elif participants and (m.group(1) not in participants or m.group(3) not in participants):
                    errors.append(f"{file_rel} diagram #{idx}: undeclared participant in '{ln}'")
        if block_depth != 0:
            errors.append(f"{file_rel} diagram #{idx}: unclosed alt/opt block")

    elif header == "stateDiagram-v2":
        trans_pat = re.compile(r"^(\[\*\]|[A-Za-z0-9_]+)\s*-->\s*(\[\*\]|[A-Za-z0-9_]+)(?:\s*:\s*.+)?$")
        for ln_no, ln in enumerate(lines[1:], 2):
            if ln.startswith("state "):
                continue
            if not trans_pat.match(ln):
                errors.append(f"{file_rel} diagram #{idx}: invalid state transition '{ln}'")
    else:
        errors.append(f"{file_rel} diagram #{idx}: unsupported Mermaid header '{header}'")

    return errors


def _read_required_file(path: str, errors: list[str], rel_base: str) -> str:
    if not os.path.exists(path):
        errors.append(f"Missing required architecture document: {os.path.relpath(path, rel_base)}")
        return ""
    with open(path, encoding="utf-8") as f:
        return f.read()


def _check_sql_rls_composition(ti_txt: str, errors: list[str]) -> None:
    """Parse SQL CREATE POLICY statements in tenant-isolation.md and verify role alignment."""
    sql_blocks = re.findall(r"```sql\n(.*?)```", ti_txt, re.S)
    sql_text = "\n".join(sql_blocks)

    permissive_roles: dict[str, set[str]] = defaultdict(set)
    restrictive_roles: dict[str, set[str]] = defaultdict(set)

    policy_pat = re.compile(
        r"CREATE\s+POLICY\s+([a-z0-9_]+)\s+ON\s+([a-z]+\.[a-z_]+)\s+"
        r"AS\s+(PERMISSIVE|RESTRICTIVE)\s+FOR\s+[A-Z]+\s+TO\s+([a-z0-9_,\s]+?)\s+(?:USING|WITH\s+CHECK)",
        re.I | re.S,
    )
    for m in policy_pat.finditer(sql_text):
        table = m.group(2).lower()
        ptype = m.group(3).upper()
        roles = {r.strip() for r in m.group(4).split(",") if r.strip()}
        if ptype == "PERMISSIVE":
            permissive_roles[table].update(roles)
        else:
            restrictive_roles[table].update(roles)

    global_no_public_guardrail = {"tenant.tenants"} | set(EXPECTED_CLASS_B_TABLES)
    for tbl, r_roles in restrictive_roles.items():
        if tbl in global_no_public_guardrail and "PUBLIC" in {r.upper() for r in r_roles}:
            errors.append(f"tenant-isolation.md: global Class A/B table '{tbl}' must not carry TO PUBLIC restrictive guardrail")
        for role in sorted(r_roles):
            if role.upper() == "PUBLIC":
                continue
            if role not in permissive_roles.get(tbl, set()):
                errors.append(
                    f"tenant-isolation.md: SQL RESTRICTIVE policy on '{tbl}' targets '{role}' without matching PERMISSIVE policy"
                )

    # Wave 0B.2.1 Class C messaging boundary checks:
    # 1. messaging.outbox_events keeps PERMISSIVE dispatch for pasal_worker_relay without a worker or PUBLIC RESTRICTIVE policy.
    if "pasal_worker_relay" not in permissive_roles.get("messaging.outbox_events", set()):
        errors.append("tenant-isolation.md: messaging.outbox_events must define PERMISSIVE SQL policies for pasal_worker_relay")
    outbox_restrictive = {r.upper() for r in restrictive_roles.get("messaging.outbox_events", set())}
    if "PASAL_WORKER_RELAY" in outbox_restrictive or "PUBLIC" in outbox_restrictive:
        errors.append(
            "tenant-isolation.md: messaging.outbox_events must NOT apply a RESTRICTIVE policy to pasal_worker_relay or PUBLIC (breaks cross-tenant envelope dispatch)"
        )
    if "pasal_app_runtime" not in permissive_roles.get("messaging.outbox_events", set()) or "PASAL_APP_RUNTIME" not in outbox_restrictive:
        errors.append("tenant-isolation.md: messaging.outbox_events must pair PERMISSIVE and RESTRICTIVE policies for pasal_app_runtime")

    # 2. messaging.inbox_messages and messaging.notification_templates must pair PERMISSIVE + RESTRICTIVE for pasal_worker_relay.
    for scoped_tbl in ("messaging.inbox_messages", "messaging.notification_templates"):
        if "pasal_worker_relay" not in permissive_roles.get(scoped_tbl, set()):
            errors.append(f"tenant-isolation.md: {scoped_tbl} must define PERMISSIVE SQL policy for pasal_worker_relay")
        if "pasal_worker_relay" not in restrictive_roles.get(scoped_tbl, set()):
            errors.append(f"tenant-isolation.md: {scoped_tbl} must pair RESTRICTIVE SQL policy for pasal_worker_relay")

    # 3. Column-restricted GRANTS on messaging.outbox_events for pasal_worker_relay (exclude payload from SELECT; restrict UPDATE columns).
    if not re.search(r"REVOKE\s+ALL\s+ON\s+messaging\.outbox_events\s+FROM\s+PUBLIC", sql_text, re.I):
        errors.append("tenant-isolation.md: missing explicit REVOKE ALL ON messaging.outbox_events FROM PUBLIC")

    worker_sel_grants = re.findall(
        r"GRANT\s+SELECT\s*(?:\(([^)]+)\))?\s+ON\s+messaging\.outbox_events\s+TO\s+[^;]*\bpasal_worker_relay\b",
        sql_text,
        re.I | re.S,
    )
    if not worker_sel_grants:
        errors.append("tenant-isolation.md: missing column-restricted GRANT SELECT (...) ON messaging.outbox_events TO pasal_worker_relay")
    else:
        for cols_raw in worker_sel_grants:
            cols = {c.strip().lower() for c in cols_raw.split(",") if c.strip()}
            if not cols:
                errors.append("tenant-isolation.md: pasal_worker_relay SELECT grant on messaging.outbox_events must be column-restricted (cannot be table-wide)")
            elif "payload" in cols:
                errors.append("tenant-isolation.md: pasal_worker_relay cross-tenant SELECT grant on messaging.outbox_events must exclude raw 'payload'")

    worker_upd_grants = re.findall(
        r"GRANT\s+UPDATE\s*(?:\(([^)]+)\))?\s+ON\s+messaging\.outbox_events\s+TO\s+[^;]*\bpasal_worker_relay\b",
        sql_text,
        re.I | re.S,
    )
    if not worker_upd_grants:
        errors.append("tenant-isolation.md: missing column-restricted GRANT UPDATE (status, attempts, next_retry_at) ON messaging.outbox_events TO pasal_worker_relay")
    else:
        for cols_raw in worker_upd_grants:
            cols = {c.strip().lower() for c in cols_raw.split(",") if c.strip()}
            if cols != {"status", "attempts", "next_retry_at"}:
                errors.append(
                    "tenant-isolation.md: pasal_worker_relay UPDATE grant on messaging.outbox_events must be strictly column-restricted to (status, attempts, next_retry_at)"
                )


_OUTBOX_TABLE_REF = re.compile(r"\b(?:messaging\.)?outbox_events\b|\boutbox\b", re.I)

_OUTBOX_POLICY_CLAIM_PATTERNS = [
    re.compile(
        r"\bpaired\b[^.;|]{0,60}\b(?:PERMISSIVE\s*(?:and|\+|&|/|with)\s*RESTRICTIVE|"
        r"RESTRICTIVE\s*(?:and|\+|&|/|with)\s*PERMISSIVE|polic(?:y|ies))\b",
        re.I,
    ),
    re.compile(
        r"\b(?:PERMISSIVE\s*(?:and|\+|&|/)\s*RESTRICTIVE|RESTRICTIVE\s*(?:and|\+|&|/)\s*PERMISSIVE)"
        r"\s+(?:paired\s+|worker[- ]specific\s+|worker\s+|pasal_worker_relay\s+)?polic(?:y|ies)\b",
        re.I,
    ),
    re.compile(
        r"\bpair(?:s|ed|ing)?\s+(?:both\s+)?(?:worker[- ]specific\s+|worker\s+)?"
        r"(?:PERMISSIVE\s*(?:and|\+|&|/)\s*RESTRICTIVE|RESTRICTIVE\s*(?:and|\+|&|/)\s*PERMISSIVE|worker\s+polic(?:y|ies))\b",
        re.I,
    ),
    re.compile(r"\b(?:both|dual|paired)\s+worker\s+polic(?:y|ies)\b", re.I),
    re.compile(r"\bpaired\s+(?:with\s+)?(?:a\s+|an\s+)?(?:worker[- ]specific\s+|worker\s+)?RESTRICTIVE\b", re.I),
    re.compile(
        r"\b(?:uses?|has|have|had|with|enforces?|retains?|applies?|defines?|requires?|maintains?)\s+"
        r"(?:both\s+)?(?:PERMISSIVE\s*(?:and|\+|&|/)\s*RESTRICTIVE|RESTRICTIVE\s*(?:and|\+|&|/)\s*PERMISSIVE)\b",
        re.I,
    ),
    re.compile(
        r"\b(?:is|are|was|were)\s+paired\s+(?:PERMISSIVE\s*(?:and|\+|&|/)\s*RESTRICTIVE|"
        r"RESTRICTIVE\s*(?:and|\+|&|/)\s*PERMISSIVE|worker\s+polic(?:y|ies))\b",
        re.I,
    ),
    re.compile(r"\b(?:worker[- ]specific|worker|pasal_worker_relay)\s+RESTRICTIVE\s+polic(?:y|ies)\b", re.I),
    re.compile(
        r"\bRESTRICTIVE\s+(?:worker[- ]specific\s+|worker\s+)?polic(?:y|ies)\s+(?:on|for|to)\s+"
        r"(?:pasal_worker_relay|workers?|outbox(?:_events)?)\b",
        re.I,
    ),
    re.compile(
        r"\b(?:pasal_worker_relay|worker)\b[^.;|]{0,50}\b(?:has|have|had|uses?|used|with|enforces?|applies?|carries?|gets?|receives?)\s+"
        r"(?:a\s+|an\s+|paired\s+|both\s+PERMISSIVE\s*(?:and|\+|&|/)\s*)?RESTRICTIVE\b",
        re.I,
    ),
]

_OUTBOX_LOCAL_NEGATIONS = [
    re.compile(r"\bno\s+(?:worker[- ]specific\s+|worker\s+)?(?:paired\s+)?(?:PERMISSIVE\s*(?:and|\+|&|/)\s*)?RESTRICTIVE\b", re.I),
    re.compile(r"\bwithout\s+(?:a\s+|any\s+)?(?:worker[- ]specific\s+|worker\s+)?(?:paired\s+)?(?:PERMISSIVE\s*(?:and|\+|&|/)\s*)?RESTRICTIVE\b", re.I),
    re.compile(r"\bwithout\s+(?:a\s+|any\s+)?paired\s+(?:worker[- ]specific\s+|worker\s+)?polic", re.I),
    re.compile(r"\bno\s+paired\s+(?:worker[- ]specific\s+|worker\s+|PERMISSIVE\s*(?:and|\+|&|/)\s*RESTRICTIVE\s+)?polic", re.I),
    re.compile(
        r"\b(?:omits?|omitted|lacks?|lacked|excludes?|excluded|removes?|removed|avoids?|avoided)\s+"
        r"(?:a\s+|any\s+|the\s+)?(?:worker[- ]specific\s+|worker\s+)?(?:paired\s+)?(?:PERMISSIVE\s*(?:and|\+|&|/)\s*)?RESTRICTIVE\b",
        re.I,
    ),
    re.compile(
        r"\b(?:does|do|did|is|are|was|were|must|should|can)\s*(?:not|n't)\s+"
        r"(?:have|use|pair|enforce|apply|require|include|carry|define|hold|add|maintain|retain)\s+"
        r"(?:a\s+|any\s+|the\s+|such\s+)?(?:worker[- ]specific\s+|worker\s+|paired\s+|both\s+)?"
        r"(?:(?:PERMISSIVE\s*(?:and|\+|&|/)\s*)?RESTRICTIVE|paired|worker\s+polic)",
        re.I,
    ),
    re.compile(r"\b(?:is|are|was|were)\s+not\s+paired\b", re.I),
    re.compile(r"\bnot\s+paired\s+(?:PERMISSIVE|with|for|on)\b", re.I),
    re.compile(
        r"\b(?:never|prohibit(?:s|ed)?|forbid(?:s|den)?)\s+(?:using|having|adding|applying|pairing)?\s*"
        r"(?:a\s+|any\s+)?(?:worker[- ]specific\s+|worker\s+)?(?:paired\s+)?(?:(?:PERMISSIVE\s*(?:and|\+|&|/)\s*)?RESTRICTIVE|paired)\b",
        re.I,
    ),
    re.compile(r"\bnot\s+(?:on|for|to)\s+(?:messaging\.)?outbox(?:_events)?\b", re.I),
]

_OUTBOX_HISTORICAL_ERROR_ATTR = [
    re.compile(
        r"\b(?:inaccurately|falsely|erroneously|wrongly|mistakenly|incorrectly)\s+"
        r"(?:claimed|stated|asserted|grouped|described|documented|assumed|reported|treated)\b",
        re.I,
    ),
    re.compile(
        r"\b(?:inaccurate|false|erroneous|mistaken|incorrect|disproven|rejected|invalid|prohibited)\s+"
        r"(?:claim|assertion|statement|assumption|grouping)\b",
        re.I,
    ),
    re.compile(r",\s*which\s+(?:was|is)\s+(?:inaccurate|false|erroneous|incorrect|wrong|mistaken)\b", re.I),
    re.compile(
        r"^\s*(?:[-*]\s*)?(?:inaccuracy\s+corrected|defect\s+(?:identified|corrected)|corrected\s+(?:inaccuracy|defect|false\s+claim))"
        r"\s*:\s*.*?\bpreviously\s+(?:grouped|claimed|stated|asserted|described|documented|assumed)\b",
        re.I,
    ),
]

_CLAUSE_SPLIT_RE = re.compile(
    r"\||"
    r"(?<!e\.g)(?<!i\.e)(?<!\bvs)(?<!\betc)\.(?=\s|$)|"
    r"[;!?]|"
    r",?\s+(?=(?:whereas|while|although|though|however|unlike|instead\s+of|rather\s+than|except(?:\s+that)?)\b)|"
    r",\s+(?=(?:but|yet|not\s+(?:on|for|to)\b))|"
    r"\s+\bvs\.?\s+|"
    r",\s+(?:and\s+)?(?=(?:(?:messaging|platform)\.[a-z_]+|outbox_events|inbox_messages|notification_templates|"
    r"pasal_worker_relay|pasal_app_runtime|pasal_platform_runtime|pasal_readonly_bi|the\s+outbox)\b"
    r"[^,.;]*?\b(?:is|are|was|were|has|have|had|uses?|used|pairs?|omits?|lacks?|does|do|did|enforces?|retains?|applies?|polls?|cannot|must)\b)",
    re.I,
)

_PAREN_INDEP_CLAUSE_RE = re.compile(
    r"\(([^()]*?\b(?:is|are|was|were|has|have|had|does|do|did|updated|remained|omits?|omitted|lacks?)\b[^()]*)\)",
    re.I,
)


def _split_outbox_clauses(line: str) -> list[str]:
    """Normalize inline formatting and segment a markdown line into independent clauses."""
    cleaned = line.replace("`", "").replace("**", "").replace("__", "")
    cleaned = re.sub(r"(?<!\w)\*|\*(?!\w)", "", cleaned)

    extracted: list[str] = []

    def _collect_paren(m: re.Match) -> str:
        extracted.append(m.group(1))
        return " "

    host = _PAREN_INDEP_CLAUSE_RE.sub(_collect_paren, cleaned)
    raw_segments = [host] + extracted
    clauses: list[str] = []
    for seg in raw_segments:
        for part in _CLAUSE_SPLIT_RE.split(seg):
            part_s = part.strip()
            if part_s:
                clauses.append(part_s)
    return clauses


def _clause_is_affirmative_outbox_claim(clause: str) -> bool:
    """Return True if a single clause affirmatively asserts paired or worker-RESTRICTIVE policies on outbox_events."""
    if not _OUTBOX_TABLE_REF.search(clause):
        return False
    if not any(p.search(clause) for p in _OUTBOX_POLICY_CLAIM_PATTERNS):
        return False
    if any(n.search(clause) for n in _OUTBOX_LOCAL_NEGATIONS):
        return False
    if any(h.search(clause) for h in _OUTBOX_HISTORICAL_ERROR_ATTR):
        return False
    return True


def _check_outbox_doc_claims(ti_txt: str, doc_items: list[tuple[str, str]], errors: list[str]) -> None:
    """Reject affirmative claims that outbox_events uses paired/worker-RESTRICTIVE policies and enforce TX-boundary docs."""
    for fname, content in doc_items:
        if not content:
            continue
        in_fence = False
        for ln_no, line in enumerate(content.splitlines(), 1):
            if line.strip().startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            for clause in _split_outbox_clauses(line):
                if _clause_is_affirmative_outbox_claim(clause):
                    errors.append(
                        f"{fname}:{ln_no}: inaccurate affirmative claim that messaging.outbox_events uses paired or worker-RESTRICTIVE policies"
                    )
                    break

    if ti_txt:
        if "withTenantContext" not in ti_txt or "close" not in ti_txt.lower():
            errors.append("tenant-isolation.md: must explicitly document closing the outbox poll TX before per-event withTenantContext")


def validate_docs(docs_dir: str, rel_base: str | None = None) -> tuple[list[str], list[str], dict]:
    docs_dir = os.path.abspath(docs_dir)
    if rel_base is None:
        rel_base = os.path.abspath(os.path.join(docs_dir, "..", ".."))

    md_files = sorted(glob.glob(os.path.join(docs_dir, "**", "*.md"), recursive=True))
    errors: list[str] = []
    warnings: list[str] = []

    if not md_files:
        return [f"No markdown files found in {docs_dir}"], warnings, {
            "files": 0, "logical_tables": 0, "child_tables": 0, "mermaid": []
        }

    # 1. Duplicate filenames & ADR IDs
    basenames = [os.path.basename(p) for p in md_files if not p.endswith("README.md")]
    dup_names = [k for k, v in Counter(basenames).items() if v > 1]
    if dup_names:
        errors.append(f"Duplicate document basenames: {dup_names}")

    adr_files = sorted(glob.glob(os.path.join(docs_dir, "adrs", "ADR-*.md")))
    adr_ids = [re.match(r"(ADR-\d+)", os.path.basename(p)).group(1) for p in adr_files]
    dup_adrs = [k for k, v in Counter(adr_ids).items() if v > 1]
    if dup_adrs:
        errors.append(f"Duplicate ADR IDs: {dup_adrs}")

    expected_adrs = {f"ADR-{i:03d}" for i in range(1, 11)}
    missing_adrs = sorted(expected_adrs - set(adr_ids))
    if missing_adrs:
        errors.append(f"Missing expected ADR documents: {missing_adrs}")

    # 2. Index headings per file (outside fences)
    headings_by_file: dict[str, set[str]] = {}
    file_texts: dict[str, str] = {}
    for p in md_files:
        with open(p, encoding="utf-8") as f:
            txt = f.read()
        file_texts[p] = txt
        in_fence = False
        hs: set[str] = set()
        for line in txt.splitlines():
            if line.strip().startswith("```"):
                in_fence = not in_fence
                continue
            if not in_fence:
                m = re.match(r"^#{1,6}\s+(.+)$", line)
                if m:
                    hs.add(slugify_heading(m.group(1)))
        headings_by_file[os.path.normpath(p)] = hs

    # 3. Markdown syntax, tables, links, Mermaid diagrams, placeholders, secrets, prohibited row_security bypass claims
    mermaid_reports = []
    secret_patterns = [
        re.compile(r"AIza[0-9A-Za-z\-_]{35}"),
        re.compile(r"sk-[0-9A-Za-z]{20,}"),
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
        re.compile(r"postgres://[^<\s]+:[^<\s]+@"),
    ]
    placeholder_pat = re.compile(r"\b(TODO|TBD|FIXME|XXX)\b")

    for p in md_files:
        rel = os.path.relpath(p, rel_base)
        txt = file_texts[p]
        lines = txt.splitlines()

        fence_count = sum(1 for l in lines if l.strip().startswith("```"))
        if fence_count % 2 != 0:
            errors.append(f"{rel}: odd number of code fences ({fence_count})")

        in_fence = False
        table_cols = None
        for ln_no, line in enumerate(lines, 1):
            s = line.strip()
            if s.startswith("```"):
                in_fence = not in_fence
                table_cols = None
                continue
            if in_fence:
                continue
            if s.startswith("|") and s.endswith("|"):
                cols = len(re.split(r"(?<!\\)\|", s[1:-1]))
                if table_cols is None:
                    table_cols = cols
                elif cols != table_cols:
                    errors.append(f"{rel}:{ln_no}: table column count mismatch (expected {table_cols}, got {cols})")
            else:
                table_cols = None

            if placeholder_pat.search(line):
                warnings.append(f"{rel}:{ln_no}: placeholder token found: {s}")

            # Prohibited row_security = off bypass claims
            for rpat in ROW_SECURITY_BYPASS_PATTERNS:
                if rpat.search(line) and not NEGATION_GUARD_PAT.search(line):
                    errors.append(f"{rel}:{ln_no}: prohibited row_security RLS bypass claim found")

        for pat in secret_patterns:
            if pat.search(txt):
                errors.append(f"{rel}: potential secret pattern matched ({pat.pattern})")

        # Relative link & anchor check (outside code fences)
        non_fenced_lines = []
        in_fence = False
        for line in lines:
            if line.strip().startswith("```"):
                in_fence = not in_fence
                continue
            if not in_fence:
                non_fenced_lines.append(line)
        non_fenced_txt = "\n".join(non_fenced_lines)

        for m in re.finditer(r"\[[^\]]+\]\(([^)]+)\)", non_fenced_txt):
            target = m.group(1).strip()
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            path_part, _, anchor = target.partition("#")
            resolved = os.path.normpath(p if path_part == "" else os.path.join(os.path.dirname(p), path_part))
            if not os.path.exists(resolved):
                errors.append(f"{rel}: broken link '{target}' -> {resolved}")
            elif anchor and resolved in headings_by_file and anchor not in headings_by_file[resolved]:
                errors.append(f"{rel}: broken anchor '{target}' (#{anchor} not found)")

        for idx, mb in enumerate(re.finditer(r"```mermaid\n(.*?)```", txt, re.S), 1):
            m_errs = validate_mermaid_diagram(rel, idx, mb.group(1))
            header = mb.group(1).strip().splitlines()[0].strip() if mb.group(1).strip() else ""
            mermaid_reports.append((rel, idx, header, len(m_errs) == 0))
            errors.extend(m_errs)

    # 4. Domain, schema, table, and ADR status checks
    db_txt = _read_required_file(os.path.join(docs_dir, "database-design.md"), errors, rel_base)
    defined_tables: set[str] = set()
    child_tables: set[str] = set()
    if db_txt:
        sec2_part = db_txt.split("## 3. Logical-to-Physical")[0]
        defined_tables = set(re.findall(r"\|\s*`([a-z]+\.[a-z_]+)`\s*\|", sec2_part))
        if "## 3. Logical-to-Physical" in db_txt:
            child_sec = db_txt.split("## 3. Logical-to-Physical", 1)[1]
            child_tables = set(re.findall(r"`((?:platform|sales|inventory|procurement|people|messaging)\.[a-z_]+)`", child_sec))
        else:
            errors.append("database-design.md: missing '## 3. Logical-to-Physical' child expansion section")
    all_known_tables = defined_tables | child_tables

    dom_txt = _read_required_file(os.path.join(docs_dir, "domain-boundaries.md"), errors, rel_base)
    own_txt = _read_required_file(os.path.join(docs_dir, "domain-ownership-matrix.md"), errors, rel_base)
    if dom_txt and own_txt:
        for d in EXPECTED_DOMAINS:
            if d not in dom_txt or d not in own_txt:
                errors.append(f"Domain missing from boundaries/ownership matrix: {d}")

    if db_txt:
        for s in EXPECTED_SCHEMAS:
            if f"`{s}`" not in db_txt and f"`{s}." not in db_txt:
                errors.append(f"Schema missing from database-design.md: {s}")

        schema_prefix_pat = re.compile(r"`((?:" + "|".join(EXPECTED_SCHEMAS) + r")\.[a-z_]+)`")
        for p in md_files:
            rel = os.path.relpath(p, rel_base)
            txt = file_texts[p]
            for m in schema_prefix_pat.finditer(txt):
                ref = m.group(1)
                if ref not in all_known_tables:
                    errors.append(f"{rel}: unknown schema.table reference '{ref}'")

    # Strict ADR Approved vs Proposed status line check
    for p in adr_files:
        base = os.path.basename(p)
        num = int(re.match(r"ADR-(\d+)", base).group(1))
        txt = file_texts[p]
        status_match = re.search(r"^\s*-\s*\*\*Status:\*\*\s*(.+)$", txt, re.M)
        status_line = status_match.group(1) if status_match else ""
        if 1 <= num <= 5:
            if "Approved (Owner-Fixed)" not in status_line:
                errors.append(f"{base}: Status must be 'Approved (Owner-Fixed)'")
        elif 6 <= num <= 10:
            if "Proposed (Pending Owner Approval)" not in status_line or "Approved" in status_line:
                errors.append(f"{base}: Status must be 'Proposed (Pending Owner Approval)' and not Approved")

    # 5. Five DB roles, Four RLS classes, Class B per-table & Class C SQL alignment
    ti_txt = _read_required_file(os.path.join(docs_dir, "tenant-isolation.md"), errors, rel_base)
    sr_txt = _read_required_file(os.path.join(docs_dir, "security-review.md"), errors, rel_base)
    mp_txt = _read_required_file(os.path.join(docs_dir, "migration-plan.md"), errors, rel_base)

    for role in EXPECTED_DB_ROLES:
        if ti_txt and role not in ti_txt:
            errors.append(f"tenant-isolation.md: missing DB role '{role}'")
        if sr_txt and role not in sr_txt:
            errors.append(f"security-review.md: missing DB role '{role}'")
    if mp_txt and "pasal_migrator" not in mp_txt:
        errors.append("migration-plan.md: missing 'pasal_migrator' role specification")

    for rls_cls in EXPECTED_RLS_CLASSES:
        if ti_txt and rls_cls not in ti_txt:
            errors.append(f"tenant-isolation.md: missing RLS table class '{rls_cls}'")
        if sr_txt and rls_cls not in sr_txt:
            errors.append(f"security-review.md: missing RLS table class '{rls_cls}'")
        if db_txt and rls_cls not in db_txt:
            errors.append(f"database-design.md: missing RLS table class '{rls_cls}'")

    if ti_txt:
        for token in [
            "FORCE ROW LEVEL SECURITY",
            "safe_current_tenant_uuid",
            "NOINHERIT",
            "NOBYPASSRLS",
            "security_invoker = true",
            "SET LOCAL app.current_tenant_id",
            "row_security = off",
        ]:
            if token not in ti_txt:
                errors.append(f"tenant-isolation.md: missing required security invariant '{token}'")

        # Every Class B table must be individually documented in tenant-isolation.md
        for b_tbl in EXPECTED_CLASS_B_TABLES:
            if f"`{b_tbl}`" not in ti_txt:
                errors.append(f"tenant-isolation.md: missing individual Class B table specification '{b_tbl}'")

        # Every Class C table must be explicitly documented in tenant-isolation.md
        for c_tbl in EXPECTED_CLASS_C_TABLES:
            if f"`{c_tbl}`" not in ti_txt:
                errors.append(f"tenant-isolation.md: missing Class C table specification '{c_tbl}'")

        _check_sql_rls_composition(ti_txt, errors)

    # Security Review 30-case matrix & Class C worker alignment
    if sr_txt:
        for case_no in range(1, 31):
            if f"| **{case_no}** |" not in sr_txt:
                errors.append(f"security-review.md: missing RLS/migration verification case #{case_no}")

        # Verify security-review.md matches tenant-isolation.md Class C worker denial on platform.subscriptions
        worker_row_match = re.search(r"^\|\s*`?pasal_worker_relay`?\s*\|.*$", sr_txt, re.M)
        if worker_row_match and ti_txt:
            worker_row = worker_row_match.group(0)
            if "DENIED" in ti_txt and "subscriptions" in worker_row and "DENIED" not in worker_row:
                errors.append("security-review.md: pasal_worker_relay Class C row conflicts with tenant-isolation.md denial on subscriptions")

    # Migration Plan Pattern A-D, Pattern C deferred, and pg_policies cleanup checks
    if mp_txt:
        for tok in ["Pattern A", "Pattern B", "Pattern C", "Pattern D", "pg_policies", "FORCE ROW LEVEL SECURITY", "NOBYPASSRLS", "row_security = off"]:
            if tok not in mp_txt:
                errors.append(f"migration-plan.md: missing required migration rule/pattern '{tok}'")
        pat_c_row = re.search(r"^\|\s*\*\*Pattern C[^|]*\|\s*([^|]+)\|", mp_txt, re.M)
        if not pat_c_row or "deferred" not in pat_c_row.group(1).lower() or "ready for wave 0c" in pat_c_row.group(1).lower().replace("not ready for wave 0c", ""):
            errors.append("migration-plan.md: Pattern C maintenance identity must be explicitly marked DEFERRED")
        if "rolls back" not in mp_txt.lower() and "rollback" not in mp_txt.lower():
            errors.append("migration-plan.md: missing Pattern B failure rollback behavior")

    # Consistency between migration-plan.md and acceptance reports
    for rep_name in ["wave-0b1-acceptance-report.md", "wave-0b2-acceptance-report.md"]:
        rep_path = os.path.join(docs_dir, rep_name)
        if os.path.exists(rep_path):
            with open(rep_path, encoding="utf-8") as f:
                rep_txt = f.read()
            if "Pattern C" in rep_txt and "deferred" not in rep_txt.lower():
                errors.append(f"{rep_name}: must preserve Pattern C deferred status")

    doc_items = [(os.path.relpath(p, rel_base), file_texts[p]) for p in md_files]
    _check_outbox_doc_claims(ti_txt, doc_items, errors)

    # 6. Numeric precision dimensions & unresolved rounding policy checks
    ai_txt = _read_required_file(os.path.join(docs_dir, "accounting-invariants.md"), errors, rel_base)
    if ai_txt:
        for dim in EXPECTED_PRECISION_DIMENSIONS:
            if dim not in ai_txt:
                errors.append(f"accounting-invariants.md: missing precision dimension '{dim}'")
        for scale in ["NUMERIC(18,4)", "NUMERIC(18,6)", "NUMERIC(18,8)", "FOR UPDATE", "FOR SHARE", "DEFERRABLE"]:
            if scale not in ai_txt:
                errors.append(f"accounting-invariants.md: missing required invariant/scale '{scale}'")
        if "OD-FIN-07" not in ai_txt or "unresolved" not in ai_txt.lower():
            errors.append("accounting-invariants.md: must mark rounding mode/variance policy as unresolved pending OD-FIN-07")

    # 7. Open-Decision ID cross-reference integrity (OD-FIN-* / OD-TEC-*)
    od_txt = _read_required_file(os.path.join(docs_dir, "open-decisions.md"), errors, rel_base)
    if od_txt:
        defined_ods = set(re.findall(r"\*\*(OD-(?:FIN|TEC)-\d{2})\*\*", od_txt))
        if not defined_ods:
            errors.append("open-decisions.md: no OD-FIN-* / OD-TEC-* definitions found")
        else:
            for p in md_files:
                rel = os.path.relpath(p, rel_base)
                txt = file_texts[p]
                for ref_od in sorted(set(re.findall(r"\b(OD-(?:FIN|TEC)-\d{2})\b", txt))):
                    if ref_od not in defined_ods:
                        errors.append(f"{rel}: references undefined open decision '{ref_od}'")

    # 8. Canonical 5-state offline/payment lifecycle check
    om_txt = _read_required_file(os.path.join(docs_dir, "offline-operation-matrix.md"), errors, rel_base)
    os_txt = _read_required_file(os.path.join(docs_dir, "offline-sync.md"), errors, rel_base)
    for st in EXPECTED_OFFLINE_STATES:
        if om_txt and st not in om_txt:
            errors.append(f"offline-operation-matrix.md: missing canonical state '{st}'")
        if os_txt and st not in os_txt:
            errors.append(f"offline-sync.md: missing canonical state '{st}'")

    stats = {
        "files": len(md_files),
        "logical_tables": len(defined_tables),
        "child_tables": len(child_tables - defined_tables),
        "mermaid": mermaid_reports,
    }
    return errors, warnings, stats


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Pasal architecture markdown documentation.")
    parser.add_argument("--docs-dir", default=DEFAULT_DOCS_DIR, help="Path to docs/architecture directory")
    args = parser.parse_args()

    errors, warnings, stats = validate_docs(args.docs_dir, rel_base=ROOT)
    print(f"Discovered {stats['files']} architecture markdown files.")
    print(f"Defined logical tables: {stats['logical_tables']} (+{stats['child_tables']} documented child tables)")
    print(f"Validated {len(stats['mermaid'])} Mermaid diagrams individually:")
    for rel, idx, hdr, ok in stats["mermaid"]:
        print(f"  - [{'PASS' if ok else 'FAIL'}] {rel} #{idx} ({hdr})")
    print(f"Warnings: {len(warnings)}")
    for w in warnings:
        print(f"  WARN: {w}")
    print(f"Errors: {len(errors)}")
    for e in errors:
        print(f"  ERR: {e}")

    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
