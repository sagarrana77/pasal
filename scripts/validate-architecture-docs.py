#!/usr/bin/env python3
"""
Pasal Architecture Documentation Static Validator (Wave 0B.1)
Zero external dependencies; validates Markdown structure, tables, relative links/anchors,
individual Mermaid diagrams, domain/schema/table cross-references, ADR statuses,
5 DB roles & 4 RLS classes, 5 precision dimensions, OD-* open-decision integrity,
security/accounting/offline invariants, unresolved placeholders, and secret hygiene.
"""

import argparse
import glob
import os
import re
import sys
from collections import Counter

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

    # 3. Markdown syntax, tables, links, Mermaid diagrams, placeholders, secrets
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

        # Fenced code block parity
        fence_count = sum(1 for l in lines if l.strip().startswith("```"))
        if fence_count % 2 != 0:
            errors.append(f"{rel}: odd number of code fences ({fence_count})")

        # Markdown table column consistency (outside fences)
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

        # Individual Mermaid diagram validation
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

    # 5. Five DB roles & Four RLS classes across security/DB/migration docs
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

    # Required security invariants
    if ti_txt:
        for token in ["FORCE ROW LEVEL SECURITY", "safe_current_tenant_uuid", "NOINHERIT", "NOBYPASSRLS", "security_invoker = true", "SET LOCAL app.current_tenant_id"]:
            if token not in ti_txt:
                errors.append(f"tenant-isolation.md: missing required security invariant '{token}'")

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
