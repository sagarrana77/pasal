#!/usr/bin/env python3
"""
Negative and positive fixture unit tests for scripts/validate-architecture-docs.py.
Uses isolated temporary copies so workspace documentation is never modified.
"""

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
REAL_DOCS_DIR = os.path.join(ROOT, "docs", "architecture")
VALIDATOR_PATH = os.path.join(ROOT, "scripts", "validate-architecture-docs.py")

spec = importlib.util.spec_from_file_location("validate_architecture_docs", VALIDATOR_PATH)
validator = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(validator)


class ArchitectureValidatorTests(unittest.TestCase):
    def _copy_docs(self, tmp_root: str) -> str:
        dest = os.path.join(tmp_root, "docs", "architecture")
        shutil.copytree(REAL_DOCS_DIR, dest)
        return dest

    def test_real_docs_pass_via_cli(self) -> None:
        proc = subprocess.run(
            [sys.executable, VALIDATOR_PATH, "--docs-dir", REAL_DOCS_DIR],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, msg=f"CLI failed:\n{proc.stdout}\n{proc.stderr}")
        self.assertIn("Errors: 0", proc.stdout)

    def test_catches_broken_relative_link(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = self._copy_docs(tmp)
            target = os.path.join(docs_dir, "system-overview.md")
            with open(target, "a", encoding="utf-8") as f:
                f.write("\nSee [Missing](./does-not-exist.md).\n")
            errors, _, _ = validator.validate_docs(docs_dir, tmp)
            self.assertTrue(any("broken link './does-not-exist.md'" in e for e in errors), errors)

    def test_catches_broken_anchor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = self._copy_docs(tmp)
            target = os.path.join(docs_dir, "system-overview.md")
            with open(target, "a", encoding="utf-8") as f:
                f.write("\nSee [Missing Anchor](./README.md#non-existent-anchor-xyz).\n")
            errors, _, _ = validator.validate_docs(docs_dir, tmp)
            self.assertTrue(any("broken anchor './README.md#non-existent-anchor-xyz'" in e for e in errors), errors)

    def test_catches_table_column_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = self._copy_docs(tmp)
            target = os.path.join(docs_dir, "system-overview.md")
            with open(target, "a", encoding="utf-8") as f:
                f.write("\n| A | B |\n|---|---|\n| 1 |\n")
            errors, _, _ = validator.validate_docs(docs_dir, tmp)
            self.assertTrue(any("table column count mismatch" in e for e in errors), errors)

    def test_catches_odd_code_fence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = self._copy_docs(tmp)
            target = os.path.join(docs_dir, "system-overview.md")
            with open(target, "a", encoding="utf-8") as f:
                f.write("\n```sql\nSELECT 1;\n")
            errors, _, _ = validator.validate_docs(docs_dir, tmp)
            self.assertTrue(any("odd number of code fences" in e for e in errors), errors)

    def test_catches_bad_mermaid_diagram(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = self._copy_docs(tmp)
            target = os.path.join(docs_dir, "system-overview.md")
            with open(target, "a", encoding="utf-8") as f:
                f.write("\n```mermaid\nflowchart INVALID_DIR\n    A --> B\n```\n")
            errors, _, _ = validator.validate_docs(docs_dir, tmp)
            self.assertTrue(any("invalid flowchart direction" in e for e in errors), errors)

    def test_catches_proposed_adr_marked_approved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = self._copy_docs(tmp)
            adr6 = os.path.join(docs_dir, "adrs", "ADR-006-modular-monolith.md")
            with open(adr6, encoding="utf-8") as f:
                txt = f.read().replace(
                    "Proposed (Pending Owner Approval)", "Approved (Owner-Fixed)"
                )
            with open(adr6, "w", encoding="utf-8") as f:
                f.write(txt)
            errors, _, _ = validator.validate_docs(docs_dir, tmp)
            self.assertTrue(any("ADR-006-modular-monolith.md" in e for e in errors), errors)

    def test_catches_missing_domain_from_ownership_matrix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = self._copy_docs(tmp)
            own = os.path.join(docs_dir, "domain-ownership-matrix.md")
            with open(own, encoding="utf-8") as f:
                txt = f.read().replace("ChefAI", "CulinaryRemoved")
            with open(own, "w", encoding="utf-8") as f:
                f.write(txt)
            errors, _, _ = validator.validate_docs(docs_dir, tmp)
            self.assertTrue(any("Domain missing from boundaries/ownership matrix: ChefAI" in e for e in errors), errors)

    def test_catches_unknown_schema_table_reference(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = self._copy_docs(tmp)
            target = os.path.join(docs_dir, "system-overview.md")
            with open(target, "a", encoding="utf-8") as f:
                f.write("\nUnknown table `sales.non_existent_phantom_table`.\n")
            errors, _, _ = validator.validate_docs(docs_dir, tmp)
            self.assertTrue(any("unknown schema.table reference 'sales.non_existent_phantom_table'" in e for e in errors), errors)

    def test_catches_undefined_open_decision_reference(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = self._copy_docs(tmp)
            target = os.path.join(docs_dir, "system-overview.md")
            with open(target, "a", encoding="utf-8") as f:
                f.write("\nPending OD-FIN-99 decision.\n")
            errors, _, _ = validator.validate_docs(docs_dir, tmp)
            self.assertTrue(any("undefined open decision 'OD-FIN-99'" in e for e in errors), errors)

    def test_catches_missing_rls_class_or_role(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = self._copy_docs(tmp)
            ti = os.path.join(docs_dir, "tenant-isolation.md")
            with open(ti, encoding="utf-8") as f:
                txt = f.read().replace("pasal_readonly_bi", "pasal_other_bi")
            with open(ti, "w", encoding="utf-8") as f:
                f.write(txt)
            errors, _, _ = validator.validate_docs(docs_dir, tmp)
            self.assertTrue(any("missing DB role 'pasal_readonly_bi'" in e for e in errors), errors)

    def test_catches_missing_precision_dimension(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = self._copy_docs(tmp)
            ai = os.path.join(docs_dir, "accounting-invariants.md")
            with open(ai, encoding="utf-8") as f:
                txt = f.read().replace("Currency Quantum Precision", "Currency Scale")
            with open(ai, "w", encoding="utf-8") as f:
                f.write(txt)
            errors, _, _ = validator.validate_docs(docs_dir, tmp)
            self.assertTrue(any("missing precision dimension 'Currency Quantum Precision'" in e for e in errors), errors)

    def test_catches_secret_leak(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = self._copy_docs(tmp)
            target = os.path.join(docs_dir, "system-overview.md")
            with open(target, "a", encoding="utf-8") as f:
                f.write("\npostgres://admin:supersecretpassword@db.example.com:5432/pasal\n")
            errors, _, _ = validator.validate_docs(docs_dir, tmp)
            self.assertTrue(any("potential secret pattern matched" in e for e in errors), errors)

    def test_catches_prohibited_row_security_bypass_claim(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = self._copy_docs(tmp)
            mp = os.path.join(docs_dir, "migration-plan.md")
            with open(mp, "a", encoding="utf-8") as f:
                f.write("\nBackfill uses row_security = off to bypass RLS safely.\n")
            errors, _, _ = validator.validate_docs(docs_dir, tmp)
            self.assertTrue(any("prohibited row_security RLS bypass claim" in e for e in errors), errors)

    def test_catches_missing_class_b_per_table_coverage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = self._copy_docs(tmp)
            ti = os.path.join(docs_dir, "tenant-isolation.md")
            with open(ti, encoding="utf-8") as f:
                txt = f.read().replace("`intelligence.ai_evaluations`", "`intelligence.removed_eval`")
            with open(ti, "w", encoding="utf-8") as f:
                f.write(txt)
            errors, _, _ = validator.validate_docs(docs_dir, tmp)
            self.assertTrue(any("missing individual Class B table specification 'intelligence.ai_evaluations'" in e for e in errors), errors)

    def test_catches_restrictive_role_without_permissive_policy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = self._copy_docs(tmp)
            ti = os.path.join(docs_dir, "tenant-isolation.md")
            with open(ti, encoding="utf-8") as f:
                txt = f.read().replace(
                    "AS RESTRICTIVE FOR ALL TO pasal_app_runtime",
                    "AS RESTRICTIVE FOR ALL TO pasal_app_runtime, pasal_worker_relay",
                )
            with open(ti, "w", encoding="utf-8") as f:
                f.write(txt)
            errors, _, _ = validator.validate_docs(docs_dir, tmp)
            self.assertTrue(
                any("SQL RESTRICTIVE policy on 'platform.subscriptions' targets 'pasal_worker_relay' without matching PERMISSIVE policy" in e for e in errors),
                errors,
            )

    def test_catches_pattern_c_not_marked_deferred(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = self._copy_docs(tmp)
            mp = os.path.join(docs_dir, "migration-plan.md")
            with open(mp, encoding="utf-8") as f:
                txt = f.read().replace("**DEFERRED (Not Ready for Wave 0C)**", "**READY FOR WAVE 0C**")
            with open(mp, "w", encoding="utf-8") as f:
                f.write(txt)
            errors, _, _ = validator.validate_docs(docs_dir, tmp)
            self.assertTrue(any("Pattern C maintenance identity must be explicitly marked DEFERRED" in e for e in errors), errors)

    def test_catches_missing_security_verification_case_30(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = self._copy_docs(tmp)
            sr = os.path.join(docs_dir, "security-review.md")
            with open(sr, encoding="utf-8") as f:
                txt = f.read().replace("| **30** |", "| **99** |")
            with open(sr, "w", encoding="utf-8") as f:
                f.write(txt)
            errors, _, _ = validator.validate_docs(docs_dir, tmp)
            self.assertTrue(any("missing RLS/migration verification case #30" in e for e in errors), errors)

    def test_catches_worker_restrictive_policy_on_outbox_events(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = self._copy_docs(tmp)
            ti = os.path.join(docs_dir, "tenant-isolation.md")
            with open(ti, encoding="utf-8") as f:
                txt = f.read().replace(
                    "CREATE POLICY outbox_worker_relay_permissive ON messaging.outbox_events",
                    "CREATE POLICY outbox_worker_restrictive ON messaging.outbox_events\n"
                    "  AS RESTRICTIVE FOR ALL TO pasal_worker_relay\n"
                    "  USING (tenant_id = app_security.safe_current_tenant_uuid());\n"
                    "CREATE POLICY outbox_worker_relay_permissive ON messaging.outbox_events",
                )
            with open(ti, "w", encoding="utf-8") as f:
                f.write(txt)
            errors, _, _ = validator.validate_docs(docs_dir, tmp)
            self.assertTrue(
                any("messaging.outbox_events must NOT apply a RESTRICTIVE policy to pasal_worker_relay or PUBLIC" in e for e in errors),
                errors,
            )

    def test_catches_public_restrictive_policy_on_outbox_events(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = self._copy_docs(tmp)
            ti = os.path.join(docs_dir, "tenant-isolation.md")
            with open(ti, encoding="utf-8") as f:
                txt = f.read().replace(
                    "CREATE POLICY outbox_app_tenant_restrictive ON messaging.outbox_events\n  AS RESTRICTIVE FOR ALL TO pasal_app_runtime",
                    "CREATE POLICY outbox_app_tenant_restrictive ON messaging.outbox_events\n  AS RESTRICTIVE FOR ALL TO PUBLIC",
                )
            with open(ti, "w", encoding="utf-8") as f:
                f.write(txt)
            errors, _, _ = validator.validate_docs(docs_dir, tmp)
            self.assertTrue(
                any("messaging.outbox_events must NOT apply a RESTRICTIVE policy to pasal_worker_relay or PUBLIC" in e for e in errors),
                errors,
            )

    def test_catches_unrestricted_outbox_select_payload_and_update_grants(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = self._copy_docs(tmp)
            ti = os.path.join(docs_dir, "tenant-isolation.md")
            with open(ti, encoding="utf-8") as f:
                txt = f.read().replace(
                    "GRANT SELECT (id, tenant_id, event_type, event_version, aggregate_type, aggregate_id, trace_id, status, attempts, next_retry_at, created_at)",
                    "GRANT SELECT (id, tenant_id, payload)",
                ).replace(
                    "GRANT UPDATE (status, attempts, next_retry_at)",
                    "GRANT UPDATE",
                )
            with open(ti, "w", encoding="utf-8") as f:
                f.write(txt)
            errors, _, _ = validator.validate_docs(docs_dir, tmp)
            self.assertTrue(any("must exclude raw 'payload'" in e for e in errors), errors)
            self.assertTrue(any("must be strictly column-restricted to (status, attempts, next_retry_at)" in e for e in errors), errors)

    def test_catches_false_outbox_paired_restrictive_claim_in_report(self) -> None:
        affirmative_variants = [
            "messaging.outbox_events has paired PERMISSIVE and RESTRICTIVE worker policies.",
            "The outbox_events worker policy is paired PERMISSIVE + RESTRICTIVE.",
            "The outbox_events and inbox_messages tables both have paired worker policies.",
        ]
        for claim in affirmative_variants:
            with self.subTest(claim=claim):
                with tempfile.TemporaryDirectory() as tmp:
                    docs_dir = self._copy_docs(tmp)
                    rep = os.path.join(docs_dir, "wave-0b2-acceptance-report.md")
                    with open(rep, "a", encoding="utf-8") as f:
                        f.write(f"\n- {claim}\n")
                    errors, _, _ = validator.validate_docs(docs_dir, tmp)
                    self.assertTrue(
                        any("inaccurate affirmative claim that messaging.outbox_events uses paired or worker-RESTRICTIVE policies" in e for e in errors),
                        f"Expected error for '{claim}', got: {errors}",
                    )

    def test_catches_affirmative_claim_with_unrelated_negation_on_line(self) -> None:
        variants = [
            "messaging.outbox_events has paired PERMISSIVE and RESTRICTIVE worker policies; pasal_readonly_bi does not have access.",
            "messaging.outbox_events has paired PERMISSIVE and RESTRICTIVE worker policies, though PostgreSQL row_security = off does not bypass RLS.",
            "messaging.outbox_events has paired PERMISSIVE and RESTRICTIVE worker policies and does not use row_security = off.",
            "Correction: inbox_messages is fixed; messaging.outbox_events uses paired PERMISSIVE and RESTRICTIVE worker policies.",
        ]
        for line in variants:
            with self.subTest(line=line):
                with tempfile.TemporaryDirectory() as tmp:
                    docs_dir = self._copy_docs(tmp)
                    ti = os.path.join(docs_dir, "tenant-isolation.md")
                    with open(ti, "a", encoding="utf-8") as f:
                        f.write(f"\n{line}\n")
                    errors, _, _ = validator.validate_docs(docs_dir, tmp)
                    self.assertTrue(
                        any("inaccurate affirmative claim that messaging.outbox_events uses paired or worker-RESTRICTIVE policies" in e for e in errors),
                        f"Unrelated negation suppressed error for '{line}': {errors}",
                    )

    def test_catches_affirmative_claim_with_unrelated_previously_clause(self) -> None:
        variants = [
            "As noted previously, messaging.outbox_events has paired PERMISSIVE and RESTRICTIVE worker policies.",
            "Previously reviewed in Wave 0B.1; messaging.outbox_events uses paired PERMISSIVE and RESTRICTIVE worker policies.",
            "messaging.outbox_events has paired PERMISSIVE and RESTRICTIVE worker policies (inbox_messages was previously updated).",
        ]
        for line in variants:
            with self.subTest(line=line):
                with tempfile.TemporaryDirectory() as tmp:
                    docs_dir = self._copy_docs(tmp)
                    sr = os.path.join(docs_dir, "security-review.md")
                    with open(sr, "a", encoding="utf-8") as f:
                        f.write(f"\n{line}\n")
                    errors, _, _ = validator.validate_docs(docs_dir, tmp)
                    self.assertTrue(
                        any("inaccurate affirmative claim that messaging.outbox_events uses paired or worker-RESTRICTIVE policies" in e for e in errors),
                        f"Unrelated 'previously' suppressed error for '{line}': {errors}",
                    )

    def test_catches_misleading_negation_for_other_table_not_outbox(self) -> None:
        variants = [
            "messaging.outbox_events has paired PERMISSIVE and RESTRICTIVE worker policies, whereas platform.subscriptions does not.",
            "Unlike platform.subscriptions, which has no worker policies, messaging.outbox_events uses paired PERMISSIVE and RESTRICTIVE worker policies.",
        ]
        for line in variants:
            with self.subTest(line=line):
                with tempfile.TemporaryDirectory() as tmp:
                    docs_dir = self._copy_docs(tmp)
                    rep = os.path.join(docs_dir, "wave-0b2-acceptance-report.md")
                    with open(rep, "a", encoding="utf-8") as f:
                        f.write(f"\n{line}\n")
                    errors, _, _ = validator.validate_docs(docs_dir, tmp)
                    self.assertTrue(
                        any("inaccurate affirmative claim that messaging.outbox_events uses paired or worker-RESTRICTIVE policies" in e for e in errors),
                        f"Other-table negation suppressed error for '{line}': {errors}",
                    )

    def test_allows_accurate_explicit_outbox_distinctions_and_corrections(self) -> None:
        valid_lines = [
            # 4. Explicit statement that outbox has no worker-specific RESTRICTIVE policy
            "outbox_events has no worker-specific RESTRICTIVE policy.",
            # 5. Explicit PERMISSIVE-only cross-tenant dispatch statement
            "outbox_events is PERMISSIVE-only for cross-tenant dispatch polling.",
            # 6. Correct distinction between outbox and inbox/template policies
            "inbox_messages and notification_templates have paired PERMISSIVE and RESTRICTIVE worker policies; outbox_events does not.",
            "Unlike inbox_messages and notification_templates, which have paired PERMISSIVE and RESTRICTIVE worker policies, outbox_events is PERMISSIVE-only for dispatch.",
            # 7. Historical correction that clearly negates the outbox claim
            "Wave 0B.2 inaccurately claimed that messaging.outbox_events had paired PERMISSIVE and RESTRICTIVE worker policies.",
            "Correction: messaging.outbox_events does not have paired PERMISSIVE and RESTRICTIVE worker policies.",
            "Section 6 previously claimed outbox_events had paired PERMISSIVE and RESTRICTIVE worker policies, which was inaccurate.",
            # 8. Mixed sentence where inbox/template policies are paired but outbox is not
            "pasal_worker_relay uses paired PERMISSIVE and RESTRICTIVE policies on inbox_messages and notification_templates, not on outbox_events.",
            "inbox_messages and notification_templates pair PERMISSIVE and RESTRICTIVE worker policies, while outbox_events uses PERMISSIVE-only dispatch without a worker RESTRICTIVE policy.",
        ]
        for line in valid_lines:
            with self.subTest(line=line):
                with tempfile.TemporaryDirectory() as tmp:
                    docs_dir = self._copy_docs(tmp)
                    rep = os.path.join(docs_dir, "wave-0b2-acceptance-report.md")
                    with open(rep, "a", encoding="utf-8") as f:
                        f.write(f"\n{line}\n")
                    errors, _, _ = validator.validate_docs(docs_dir, tmp)
                    self.assertFalse(
                        any("inaccurate affirmative claim" in e for e in errors),
                        f"False positive on valid line '{line}': {errors}",
                    )

    def test_outbox_case_and_punctuation_variations(self) -> None:
        bad_variants = [
            "OUTBOX_EVENTS — paired permissive / restrictive policy for pasal_worker_relay!",
            "`messaging.outbox_events` & `inbox_messages`: both use paired worker policies (Permissive + Restrictive).",
            "Worker policy on **messaging.outbox_events**: paired PERMISSIVE & RESTRICTIVE.",
        ]
        for line in bad_variants:
            with self.subTest(bad=line):
                with tempfile.TemporaryDirectory() as tmp:
                    docs_dir = self._copy_docs(tmp)
                    ti = os.path.join(docs_dir, "tenant-isolation.md")
                    with open(ti, "a", encoding="utf-8") as f:
                        f.write(f"\n{line}\n")
                    errors, _, _ = validator.validate_docs(docs_dir, tmp)
                    self.assertTrue(
                        any("inaccurate affirmative claim that messaging.outbox_events uses paired or worker-RESTRICTIVE policies" in e for e in errors),
                        f"Missed case/punctuation variant '{line}': {errors}",
                    )

        good_variants = [
            "OUTBOX_EVENTS: NO worker-specific restrictive policy; PERMISSIVE-ONLY dispatch!",
            "**`messaging.outbox_events`**: *without* a worker-specific `RESTRICTIVE` policy (PERMISSIVE-only dispatch).",
        ]
        for line in good_variants:
            with self.subTest(good=line):
                with tempfile.TemporaryDirectory() as tmp:
                    docs_dir = self._copy_docs(tmp)
                    ti = os.path.join(docs_dir, "tenant-isolation.md")
                    with open(ti, "a", encoding="utf-8") as f:
                        f.write(f"\n{line}\n")
                    errors, _, _ = validator.validate_docs(docs_dir, tmp)
                    self.assertFalse(
                        any("inaccurate affirmative claim" in e for e in errors),
                        f"False positive on valid case/punctuation variant '{line}': {errors}",
                    )

    def test_catches_missing_inbox_worker_restrictive_policy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = self._copy_docs(tmp)
            ti = os.path.join(docs_dir, "tenant-isolation.md")
            with open(ti, encoding="utf-8") as f:
                txt = f.read().replace(
                    "CREATE POLICY inbox_worker_restrictive ON messaging.inbox_messages\n  AS RESTRICTIVE FOR ALL TO pasal_worker_relay",
                    "CREATE POLICY inbox_worker_restrictive ON messaging.inbox_messages\n  AS PERMISSIVE FOR ALL TO pasal_worker_relay",
                )
            with open(ti, "w", encoding="utf-8") as f:
                f.write(txt)
            errors, _, _ = validator.validate_docs(docs_dir, tmp)
            self.assertTrue(
                any("messaging.inbox_messages must pair RESTRICTIVE SQL policy for pasal_worker_relay" in e for e in errors),
                errors,
            )


if __name__ == "__main__":
    unittest.main()
