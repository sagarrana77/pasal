#!/usr/bin/env python3
"""
Pasal Wave 0B Architecture Documentation Validator
Zero external dependencies; validates Markdown structure, tables, relative links/anchors,
individual Mermaid diagrams, domain/schema/table cross-references, ADR statuses,
unresolved placeholders, and secret hygiene across docs/architecture/.
"""

import glob
import os
import re
import sys
from collections import Counter

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DOCS_DIR = os.path.join(ROOT, "docs", "architecture")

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

def main() -> int:
    md_files = sorted(glob.glob(os.path.join(DOCS_DIR, "**", "*.md"), recursive=True))
    rel_files = [os.path.relpath(p, ROOT) for p in md_files]
    print(f"Discovered {len(md_files)} architecture markdown files.")

    errors = []
    warnings = []

    # 1. Duplicate filenames & ADR IDs
    basenames = [os.path.basename(p) for p in md_files if not p.endswith("README.md")]
    dup_names = [k for k, v in Counter(basenames).items() if v > 1]
    if dup_names:
        errors.append(f"Duplicate document basenames: {dup_names}")

    adr_files = sorted(glob.glob(os.path.join(DOCS_DIR, "adrs", "ADR-*.md")))
    adr_ids = [re.match(r"(ADR-\d+)", os.path.basename(p)).group(1) for p in adr_files]
    dup_adrs = [k for k, v in Counter(adr_ids).items() if v > 1]
    if dup_adrs:
        errors.append(f"Duplicate ADR IDs: {dup_adrs}")

    # 2. Index headings per file
    headings_by_file = {}
    for p in md_files:
        txt = open(p, encoding="utf-8").read()
        in_fence = False
        hs = set()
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
        rel = os.path.relpath(p, ROOT)
        txt = open(p, encoding="utf-8").read()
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
                # Split unescaped pipes
                cols = len(re.split(r"(?<!\\)\|", s[1:-1]))
                if table_cols is None:
                    table_cols = cols
                elif cols != table_cols:
                    errors.append(f"{rel}:{ln_no}: table column count mismatch (expected {table_cols}, got {cols})")
            else:
                table_cols = None

            # Placeholder check
            if placeholder_pat.search(line):
                warnings.append(f"{rel}:{ln_no}: placeholder token found: {s}")

        # Secret scan
        for pat in secret_patterns:
            if pat.search(txt):
                errors.append(f"{rel}: potential secret pattern matched ({pat.pattern})")

        # Relative link & anchor check
        for m in re.finditer(r"\[[^\]]+\]\(([^)]+)\)", txt):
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
            header = mb.group(1).strip().splitlines()[0].strip()
            mermaid_reports.append((rel, idx, header, len(m_errs) == 0))
            errors.extend(m_errs)

    # 4. Domain, schema, table, and ADR status checks
    db_txt = open(os.path.join(DOCS_DIR, "database-design.md"), encoding="utf-8").read()
    defined_tables = set(re.findall(r"\|\s*`([a-z]+\.[a-z_]+)`\s*\|", db_txt))
    # Also include physical child expansion tables explicitly documented in Section 3
    child_tables = set(re.findall(r"`((?:platform|sales|inventory|procurement|people|messaging)\.[a-z_]+)`", db_txt.split("## 3. Logical-to-Physical")[1]))
    all_known_tables = defined_tables | child_tables

    dom_txt = open(os.path.join(DOCS_DIR, "domain-boundaries.md"), encoding="utf-8").read()
    own_txt = open(os.path.join(DOCS_DIR, "domain-ownership-matrix.md"), encoding="utf-8").read()
    for d in EXPECTED_DOMAINS:
        if d not in dom_txt or d not in own_txt:
            errors.append(f"Domain missing from boundaries/ownership matrix: {d}")

    for s in EXPECTED_SCHEMAS:
        if f"`{s}`" not in db_txt and f"`{s}." not in db_txt:
            errors.append(f"Schema missing from database-design.md: {s}")

    schema_prefix_pat = re.compile(
        r"`((?:" + "|".join(EXPECTED_SCHEMAS) + r")\.[a-z_]+)`"
    )
    for p in md_files:
        rel = os.path.relpath(p, ROOT)
        txt = open(p, encoding="utf-8").read()
        for m in schema_prefix_pat.finditer(txt):
            ref = m.group(1)
            if ref not in all_known_tables:
                errors.append(f"{rel}: unknown schema.table reference '{ref}'")

    for p in adr_files:
        base = os.path.basename(p)
        num = int(re.match(r"ADR-(\d+)", base).group(1))
        txt = open(p, encoding="utf-8").read()
        if 1 <= num <= 5 and "Approved (Owner-Fixed)" not in txt:
            errors.append(f"{base}: missing 'Approved (Owner-Fixed)'")
        if 6 <= num <= 10 and "Proposed (Pending Owner Approval)" not in txt:
            errors.append(f"{base}: missing 'Proposed (Pending Owner Approval)'")

    print(f"Defined logical tables: {len(defined_tables)} (+{len(child_tables - defined_tables)} documented child tables)")
    print(f"Validated {len(mermaid_reports)} Mermaid diagrams individually:")
    for rel, idx, hdr, ok in mermaid_reports:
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
