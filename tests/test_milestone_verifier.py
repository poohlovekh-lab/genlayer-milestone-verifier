"""Logic and consensus tests for MilestoneVerifier.

Run with:  python3 -m unittest discover -s tests -v

The contract runs against a small in-process GenLayer SDK stand-in
(tests/support/genlayer) so no GenVM bundle or network is required. The
non-deterministic layer is driven by queues, which lets the tests simulate a
validator that fetches a different page, a model that drifts on one advisory
requirement, or malformed model output.
"""

import datetime as _dt
import importlib.util
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "support"))

import genlayer  # noqa: E402  (path set up above)
from genlayer import message, nondet, vm  # noqa: E402
from genlayer.types import Address  # noqa: E402

CONTRACT_PATH = os.path.join(HERE, "..", "contracts", "milestone_verifier.py")
_SPEC = importlib.util.spec_from_file_location("milestone_verifier", CONTRACT_PATH)
mod = importlib.util.module_from_spec(_SPEC)
sys.modules["milestone_verifier"] = mod
_SPEC.loader.exec_module(mod)

CREATOR = "0x" + "11" * 20
BOB = "0x" + "22" * 20
CAROL = "0x" + "33" * 20

URL = "https://github.com/alice/milestone-verifier"
URL_2 = "https://github.com/alice/milestone-verifier/tree/v2"

REQUIREMENTS = (
    "repo_public | The repository is publicly accessible and contains a README\n"
    "?readme_quality | The README explains the design and how to run the project"
)
REQUIREMENTS_TWO_ADVISORY = (
    "repo_public | The repository is publicly accessible and contains a README\n"
    "?readme_quality | The README explains the design and how to run the project\n"
    "?tests_shown | Test output or CI status is visible on the page"
)

PAGE = (
    "alice / milestone-verifier\n"
    "Public archive\n"
    "README\n"
    "This project explains the design of the milestone verifier and how to run the tests.\n"
    "License: Apache-2.0\n"
    "Tests: 24 passed in 0.31s\n"
)

# Same subject, no shared opening text: used to simulate a validator that sees a
# different page from the leader.
PAGE_DRIFTED = (
    "Different snapshot of the archive listing\n"
    "License: Apache-2.0\n"
    "The README explains the design and how to run the project.\n"
    "Tests: 24 passed in 0.31s\n"
    "Generated at 12:00 by the mirror\n"
)

ALL_SATISFIED = {"satisfied": ["repo_public", "readme_quality"], "score": 95}


class Clock:
    """Replaces the module-level datetime so tests can move the transaction
    clock (the contract's only time source)."""

    def __init__(self):
        self.offset = 0

    def now(self, tz=None):
        return _dt.datetime.now(tz) + _dt.timedelta(seconds=self.offset)


CLOCK = Clock()


class Base(unittest.TestCase):
    def setUp(self):
        mod.datetime = CLOCK
        CLOCK.offset = 0
        nondet.reset()
        message.reset(CREATOR)

    # ---- helpers ------------------------------------------------------- #
    def deploy(self):
        message.reset(CREATOR)
        return mod.MilestoneVerifier()

    def register(
        self,
        contract,
        assignee="",
        min_score=70,
        max_attempts=3,
        requirements=REQUIREMENTS,
        domains="github.com",
        tokens="Apache-2.0",
    ):
        message.reset(CREATOR)
        return contract.register_milestone(
            "Ship the milestone verifier",
            "A public repository with a README, a license file and passing tests.",
            requirements,
            domains,
            tokens,
            min_score,
            max_attempts,
            assignee,
        )

    def answer(self, satisfied=None, score=95):
        """Queue one model answer for a single evaluation round."""
        nondet.queue_llm({"satisfied": list(satisfied or []), "score": score})

    def evaluate(self, contract, milestone_id, url=URL, who=BOB, page=PAGE):
        message.reset(who)
        if page is not None:
            nondet.set_page(url, page)
        return contract.evaluate(milestone_id, url)

    def consensus_failed(self, err):
        return str(err.data).startswith("[CONSENSUS]")


class RegistrationTests(Base):
    def test_register_stores_milestone_and_requirements(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        self.assertEqual(milestone_id, "ms-1")

        summary = contract.get_milestone(milestone_id)
        self.assertEqual(summary["state"], mod.OPEN)
        self.assertEqual(summary["creator"], CREATOR)
        self.assertEqual(summary["assignee"], str(Address.ZERO))
        self.assertEqual(summary["requirement_count"], 2)
        self.assertEqual(summary["attempts"], 0)
        self.assertTrue(summary["can_submit"])

        reqs = contract.get_requirements(milestone_id)
        self.assertEqual([r["key"] for r in reqs], ["repo_public", "readme_quality"])
        self.assertTrue(reqs[0]["mandatory"])
        self.assertFalse(reqs[1]["mandatory"])

    def test_ids_increment_and_stats_count(self):
        contract = self.deploy()
        first = self.register(contract)
        second = self.register(contract)
        self.assertEqual(first, "ms-1")
        self.assertEqual(second, "ms-2")
        self.assertEqual(contract.get_stats()["milestones_total"], 2)
        self.assertEqual(len(contract.list_milestones(0, 10)), 2)

    def test_rejects_invalid_inputs(self):
        contract = self.deploy()
        cases = [
            ("tiny", {}, "title must be"),
            ("ok title here", {"requirements": "no separator here"}, "requirement line needs"),
            (
                "ok title here",
                {"requirements": "alpha | first requirement here\nalpha | second requirement here"},
                "duplicate requirement key",
            ),
            (
                "ok title here",
                {"requirements": "?alpha | advisory only requirement"},
                "at least one requirement must be mandatory",
            ),
            ("ok title here", {"domains": "https://github.com"}, "without scheme"),
            ("ok title here", {"domains": "not a domain"}, "invalid domain"),
            ("ok title here", {"tokens": "a,b,c,d,e,f,g"}, "too many required literal strings"),
            ("ok title here", {"min_score": 101}, "min_score"),
            ("ok title here", {"max_attempts": 9}, "max_attempts"),
            ("ok title here", {"assignee": CREATOR}, "creator cannot be the assignee"),
            ("ok title here", {"assignee": "0x1234"}, "0x address or empty"),
        ]
        for title, overrides, expected in cases:
            kwargs = {
                "requirements": REQUIREMENTS,
                "domains": "github.com",
                "tokens": "Apache-2.0",
                "min_score": 70,
                "max_attempts": 3,
                "assignee": "",
            }
            kwargs.update(overrides)
            with self.assertRaises(vm.UserError, msg=expected) as ctx:
                contract.register_milestone(
                    title,
                    "A public repository with a README, a license file and tests.",
                    kwargs["requirements"],
                    kwargs["domains"],
                    kwargs["tokens"],
                    kwargs["min_score"],
                    kwargs["max_attempts"],
                    kwargs["assignee"],
                )
            self.assertIn(expected, str(ctx.exception.data), msg=str(overrides))


class EvaluationTests(Base):
    def test_pass_verifies_and_records_evidence(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        nondet.set_page(URL, PAGE)
        self.answer(["repo_public", "readme_quality"], 95)  # leader
        self.answer(["repo_public", "readme_quality"], 92)  # validator

        result = self.evaluate(contract, milestone_id)

        self.assertEqual(result["verdict"], "VERIFIED")
        self.assertEqual(result["record_id"], "ms-1#0")
        self.assertEqual(result["attempts_left"], 2)

        summary = contract.get_milestone(milestone_id)
        self.assertEqual(summary["state"], mod.VERIFIED)
        self.assertEqual(summary["assignee"], BOB)
        self.assertFalse(summary["can_submit"])

        record = contract.get_latest_record(milestone_id)
        self.assertEqual(record["verdict"], "VERIFIED")
        self.assertEqual(record["score"], 95)
        self.assertEqual(record["evidence_host"], "github.com")
        self.assertEqual(record["missing"], [])
        self.assertEqual(record["tokens_missing"], [])
        self.assertIn("Apache-2.0", record["excerpt"])
        self.assertTrue(record["rationale"])

        self.assertTrue(contract.is_evidence_used(milestone_id, URL))
        self.assertFalse(contract.is_evidence_used(milestone_id, URL_2))
        self.assertEqual(contract.get_stats()["verified_total"], 1)
        # the leader and the validator each fetched the page once
        self.assertEqual(len(nondet.render_calls()), 2)

    def test_missing_mandatory_requirement_rejects(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        nondet.set_page(URL, PAGE)
        self.answer(["readme_quality"], 80)
        self.answer(["readme_quality"], 80)

        result = self.evaluate(contract, milestone_id)

        self.assertEqual(result["verdict"], "REJECTED")
        self.assertEqual(result["missing"], ["repo_public"])
        self.assertEqual(contract.get_milestone(milestone_id)["state"], mod.REJECTED)

    def test_missing_literal_string_rejects_even_when_model_is_happy(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        page = PAGE.replace("License: Apache-2.0", "License: MIT")
        nondet.set_page(URL, page)
        self.answer(["repo_public", "readme_quality"], 100)
        self.answer(["repo_public", "readme_quality"], 100)

        result = self.evaluate(contract, milestone_id, page=page)

        self.assertEqual(result["verdict"], "REJECTED")
        self.assertEqual(result["tokens_missing"], ["Apache-2.0"])

    def test_multiple_required_strings_are_order_independent(self):
        contract = self.deploy()
        milestone_id = self.register(contract, tokens="Tests, Apache-2.0")
        nondet.set_page(URL, PAGE)
        self.answer(["repo_public", "readme_quality"], 95)
        self.answer(["repo_public", "readme_quality"], 95)

        result = self.evaluate(contract, milestone_id)
        self.assertEqual(result["verdict"], "VERIFIED")
        self.assertEqual(result["tokens_missing"], [])

    def test_low_coverage_score_rejects(self):
        contract = self.deploy()
        milestone_id = self.register(contract, min_score=90)
        nondet.set_page(URL, PAGE)
        self.answer(["repo_public", "readme_quality"], 85)
        self.answer(["repo_public", "readme_quality"], 85)

        result = self.evaluate(contract, milestone_id)

        self.assertEqual(result["verdict"], "REJECTED")

    def test_rejected_milestone_accepts_new_evidence(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        nondet.set_page(URL, PAGE)
        self.answer([], 10)
        self.answer([], 10)
        first = self.evaluate(contract, milestone_id)
        self.assertEqual(first["verdict"], "REJECTED")

        nondet.set_page(URL_2, PAGE)
        self.answer(["repo_public", "readme_quality"], 95)
        self.answer(["repo_public", "readme_quality"], 95)
        second = self.evaluate(contract, milestone_id, url=URL_2)

        self.assertEqual(second["verdict"], "VERIFIED")
        records = contract.list_records(milestone_id, 10)
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["record_id"], "ms-1#1")  # newest first

    def test_open_milestone_is_claimed_by_first_contributor(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        nondet.set_page(URL, PAGE)
        self.answer(["repo_public", "readme_quality"], 95)
        self.answer(["repo_public", "readme_quality"], 95)
        message.reset(BOB)
        contract.evaluate(milestone_id, URL)
        self.assertEqual(contract.get_milestone(milestone_id)["assignee"], BOB)

    def test_creator_cannot_submit_evidence(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        with self.assertRaises(vm.UserError) as ctx:
            self.evaluate(contract, milestone_id, who=CREATOR)
        self.assertIn("creator cannot submit evidence", str(ctx.exception.data))

    def test_only_assignee_can_submit(self):
        contract = self.deploy()
        milestone_id = self.register(contract, assignee=BOB)
        with self.assertRaises(vm.UserError) as ctx:
            self.evaluate(contract, milestone_id, who=CAROL)
        self.assertIn("only the assignee", str(ctx.exception.data))

    def test_duplicate_evidence_url_is_rejected(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        nondet.set_page(URL, PAGE)
        self.answer([], 10)
        self.answer([], 10)
        self.evaluate(contract, milestone_id)

        with self.assertRaises(vm.UserError) as ctx:
            self.evaluate(contract, milestone_id)
        self.assertIn("already evaluated", str(ctx.exception.data))

    def test_attempt_budget_is_enforced(self):
        contract = self.deploy()
        milestone_id = self.register(contract, max_attempts=1)
        nondet.set_page(URL, PAGE)
        self.answer([], 10)
        self.answer([], 10)
        self.evaluate(contract, milestone_id)

        nondet.set_page(URL_2, PAGE)
        with self.assertRaises(vm.UserError) as ctx:
            self.evaluate(contract, milestone_id, url=URL_2)
        self.assertIn("attempt budget exhausted", str(ctx.exception.data))

    def test_no_new_evidence_after_pass(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        nondet.set_page(URL, PAGE)
        self.answer(["repo_public", "readme_quality"], 95)
        self.answer(["repo_public", "readme_quality"], 95)
        self.evaluate(contract, milestone_id)

        nondet.set_page(URL_2, PAGE)
        with self.assertRaises(vm.UserError) as ctx:
            self.evaluate(contract, milestone_id, url=URL_2)
        self.assertIn("no new evidence while the milestone is VERIFIED", str(ctx.exception.data))


class UrlValidationTests(Base):
    def test_url_matrix(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        cases = {
            "http://github.com/alice/repo": "must start with https",
            "https://github.com": "bare domain",
            "https://gitlab.com/alice/repo": "not an allowed evidence domain",
            "https://user:pass@github.com/alice/repo": "plain domain",
            "https://192.168.0.1/alice/repo": "valid domain",
            "https://github.com/?tab=readme": "specific page",
            "ftp://github.com/alice/repo": "must start with https",
        }
        for url, expected in cases.items():
            with self.assertRaises(vm.UserError, msg=url) as ctx:
                self.evaluate(contract, milestone_id, url=url)
            self.assertIn(expected, str(ctx.exception.data), msg=url)
        self.assertEqual(nondet.render_calls(), [])  # no network on invalid input

    def test_subdomain_is_allowed_and_only_scheme_and_host_are_normalized(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        submitted = "HTTPS://GIST.GitHub.com/alice/abcdef/"
        normalized = "https://gist.github.com/alice/abcdef/"
        nondet.set_page(normalized, PAGE)
        self.answer(["repo_public", "readme_quality"], 95)
        self.answer(["repo_public", "readme_quality"], 95)
        message.reset(BOB)
        result = contract.evaluate(milestone_id, submitted)

        self.assertEqual(result["verdict"], "VERIFIED")
        record = contract.get_latest_record(milestone_id)
        self.assertEqual(record["evidence_url"], normalized)
        self.assertEqual(record["evidence_host"], "gist.github.com")
        # scheme and host case, and a leading www., are not meaningful
        self.assertTrue(contract.is_evidence_used(milestone_id, submitted))
        self.assertTrue(
            contract.is_evidence_used(milestone_id, "https://www.gist.github.com/alice/abcdef/")
        )
        # path case and the trailing slash are meaningful, so they stay distinct
        self.assertFalse(contract.is_evidence_used(milestone_id, "https://gist.github.com/Alice/abcdef/"))
        self.assertFalse(contract.is_evidence_used(milestone_id, "https://gist.github.com/alice/abcdef"))
        # the page was fetched from the submitted case, not a lowercased url
        self.assertEqual(nondet.render_calls(), [normalized, normalized])

    def test_path_and_query_case_are_preserved_for_fetch_store_and_dedupe(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        url = "https://github.com/Alice/Milestone-Verifier/blob/Main/README.md?Rev=ABC"
        # only the exact-case url has a page: a lowercased fetch would fail
        nondet.set_page(url, PAGE)
        self.answer(["repo_public", "readme_quality"], 95)
        self.answer(["repo_public", "readme_quality"], 95)
        result = self.evaluate(contract, milestone_id, url=url, page=None)

        self.assertEqual(result["verdict"], "VERIFIED")
        record = contract.get_latest_record(milestone_id)
        self.assertEqual(record["evidence_url"], url)
        self.assertEqual(nondet.render_calls(), [url, url])
        self.assertTrue(contract.is_evidence_used(milestone_id, url))
        self.assertFalse(contract.is_evidence_used(milestone_id, url.lower()))

    def test_trailing_slash_is_a_distinct_evidence_url(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        with_slash = URL + "/"
        nondet.set_page(URL, PAGE)
        nondet.set_page(with_slash, PAGE)
        self.answer([], 10)
        self.answer([], 10)
        self.evaluate(contract, milestone_id, page=None)

        self.assertTrue(contract.is_evidence_used(milestone_id, URL))
        self.assertFalse(contract.is_evidence_used(milestone_id, with_slash))

        # ... and the slash form is separate evidence, not a duplicate
        self.answer(["repo_public", "readme_quality"], 95)
        self.answer(["repo_public", "readme_quality"], 95)
        second = self.evaluate(contract, milestone_id, url=with_slash, page=None)
        self.assertEqual(second["verdict"], "VERIFIED")
        self.assertEqual(second["record_id"], "ms-1#1")
        self.assertEqual(contract.get_record(milestone_id, 1)["evidence_url"], with_slash)

    def test_host_case_variant_is_still_a_duplicate(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        nondet.set_page(URL, PAGE)
        self.answer([], 10)
        self.answer([], 10)
        self.evaluate(contract, milestone_id)

        with self.assertRaises(vm.UserError) as ctx:
            self.evaluate(
                contract,
                milestone_id,
                url="https://GitHub.com/alice/milestone-verifier",
            )
        self.assertIn("already evaluated", str(ctx.exception.data))


class EvidenceUrlNormalizationTests(Base):
    def test_port_and_tail_are_preserved(self):
        normalized, host = mod._check_evidence_url(
            "HTTPS://WWW.GitHub.com:8443/Alice/Repo?Tab=README#L3", ["github.com"]
        )
        self.assertEqual(normalized, "https://github.com:8443/Alice/Repo?Tab=README#L3")
        self.assertEqual(host, "github.com")

    def test_non_numeric_port_is_rejected(self):
        with self.assertRaises(vm.UserError) as ctx:
            mod._check_evidence_url("https://github.com:abc/alice/repo", ["github.com"])
        self.assertIn("port must be numeric", str(ctx.exception.data))

    def test_bare_domain_with_or_without_slash_is_rejected(self):
        for url in ("https://github.com", "https://github.com/", "https://github.com?tab=readme"):
            with self.assertRaises(vm.UserError, msg=url) as ctx:
                mod._check_evidence_url(url, ["github.com"])
            self.assertIn("specific page", str(ctx.exception.data), msg=url)


class ConsensusTests(Base):
    def test_mandatory_disagreement_fails_consensus_and_leaves_state_untouched(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        nondet.set_page(URL, PAGE)
        self.answer(["repo_public", "readme_quality"], 95)  # leader
        self.answer(["readme_quality"], 95)  # validator misses a mandatory requirement

        with self.assertRaises(vm.UserError) as ctx:
            self.evaluate(contract, milestone_id)
        self.assertTrue(self.consensus_failed(ctx.exception), str(ctx.exception.data))

        summary = contract.get_milestone(milestone_id)
        self.assertEqual(summary["state"], mod.OPEN)
        self.assertEqual(summary["attempts"], 0)
        self.assertEqual(summary["assignee"], str(Address.ZERO))
        self.assertFalse(contract.is_evidence_used(milestone_id, URL))

    def test_one_advisory_disagreement_is_tolerated(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        nondet.set_page(URL, PAGE)
        self.answer(["repo_public", "readme_quality"], 95)
        self.answer(["repo_public"], 95)

        result = self.evaluate(contract, milestone_id)
        self.assertEqual(result["verdict"], "VERIFIED")

    def test_two_advisory_disagreements_fail_consensus(self):
        contract = self.deploy()
        milestone_id = self.register(contract, requirements=REQUIREMENTS_TWO_ADVISORY)
        nondet.set_page(URL, PAGE)
        self.answer(["repo_public", "readme_quality", "tests_shown"], 95)
        self.answer(["repo_public"], 95)

        with self.assertRaises(vm.UserError) as ctx:
            self.evaluate(contract, milestone_id)
        self.assertTrue(self.consensus_failed(ctx.exception))

    def test_score_drift_within_tolerance_is_accepted(self):
        contract = self.deploy()
        milestone_id = self.register(contract, min_score=0)
        nondet.set_page(URL, PAGE)
        self.answer(["repo_public", "readme_quality"], 95)
        self.answer(["repo_public", "readme_quality"], 85)

        result = self.evaluate(contract, milestone_id)
        self.assertEqual(result["verdict"], "VERIFIED")

    def test_score_drift_beyond_tolerance_fails_consensus(self):
        contract = self.deploy()
        milestone_id = self.register(contract, min_score=0)
        nondet.set_page(URL, PAGE)
        self.answer(["repo_public", "readme_quality"], 95)
        self.answer(["repo_public", "readme_quality"], 60)

        with self.assertRaises(vm.UserError) as ctx:
            self.evaluate(contract, milestone_id)
        self.assertTrue(self.consensus_failed(ctx.exception))

    def test_validator_rejects_a_fabricated_excerpt(self):
        """The leader stored an excerpt from a page the validator cannot see."""
        contract = self.deploy()
        milestone_id = self.register(contract)
        nondet.set_page(URL, [PAGE, PAGE_DRIFTED])
        self.answer(["repo_public", "readme_quality"], 95)
        self.answer(["repo_public", "readme_quality"], 95)

        with self.assertRaises(vm.UserError) as ctx:
            self.evaluate(contract, milestone_id, page=None)
        self.assertTrue(self.consensus_failed(ctx.exception))

    def test_malformed_model_output_fails_consensus(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        nondet.set_page(URL, PAGE)
        nondet.queue_llm({"raw": "Sure! The repo looks great, I would pass it."})
        nondet.queue_llm({"raw": "Sure! The repo looks great, I would pass it."})

        with self.assertRaises(vm.UserError) as ctx:
            self.evaluate(contract, milestone_id)
        self.assertTrue(self.consensus_failed(ctx.exception))

    def test_transient_fetch_failure_propagates(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        # no page registered -> the harness raises on render
        with self.assertRaises(vm.UserError) as ctx:
            self.evaluate(contract, milestone_id, page=None)
        self.assertTrue(str(ctx.exception.data).startswith("[TRANSIENT]"))
        self.assertEqual(contract.get_milestone(milestone_id)["attempts"], 0)

    def test_tiny_page_is_an_external_error(self):
        contract = self.deploy()
        milestone_id = self.register(contract, tokens="")
        nondet.set_page(URL, "hi")
        with self.assertRaises(vm.UserError) as ctx:
            self.evaluate(contract, milestone_id, page=None)
        self.assertTrue(str(ctx.exception.data).startswith("[EXTERNAL]"))


class LeaderPayloadAuditTests(Base):
    """The persisted record is built from the leader payload, so a validator that
    only compares the verdict with its own analysis can still accept a
    self-contradictory record. These tests hand the validator a payload whose own
    fields disagree with each other, exactly as a buggy or hostile leader would.
    """

    def evaluate_with_payload(self, contract, milestone_id, patch, url=URL):
        """Run one evaluate() as BOB, rewriting the leader payload before the real
        validator_fn sees it. The mutation is only in the payload: the leader's own
        analysis still produced it, so the excerpt and literal scan are genuine."""
        real_run_nondet = mod.gl.vm.run_nondet

        def spy(leader_fn, validator_fn, **kwargs):
            def call():
                leader_value = leader_fn()
                payload = {}
                for key in leader_value:
                    payload[key] = leader_value[key]
                patch(payload)
                accepted = validator_fn(vm.Return(payload))
                if accepted is not True:
                    raise vm.UserError("[CONSENSUS] validators rejected the leader result")
                return leader_value

            return mod.Lazy(call)

        mod.gl.vm.run_nondet = spy
        try:
            message.reset(BOB)
            return contract.evaluate(milestone_id, url)
        finally:
            mod.gl.vm.run_nondet = real_run_nondet

    def assert_rejected_without_state_change(self, contract, milestone_id, patch, url=URL):
        with self.assertRaises(vm.UserError) as ctx:
            self.evaluate_with_payload(contract, milestone_id, patch, url=url)
        self.assertTrue(self.consensus_failed(ctx.exception), str(ctx.exception.data))
        summary = contract.get_milestone(milestone_id)
        self.assertEqual(summary["state"], mod.OPEN)
        self.assertEqual(summary["attempts"], 0)
        self.assertFalse(contract.is_evidence_used(milestone_id, url))

    def queue_honest_round(self, leader_score=95, validator_score=95):
        nondet.set_page(URL, PAGE)
        self.answer(["repo_public", "readme_quality"], leader_score)
        self.answer(["repo_public", "readme_quality"], validator_score)

    def test_honest_payload_is_accepted(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        self.queue_honest_round()
        result = self.evaluate_with_payload(contract, milestone_id, lambda payload: None)
        self.assertEqual(result["verdict"], "VERIFIED")

    def test_duplicate_key_in_satisfied_is_rejected(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        self.queue_honest_round()

        def patch(payload):
            payload["satisfied"] = ["repo_public", "repo_public"]
            payload["missing"] = []

        self.assert_rejected_without_state_change(contract, milestone_id, patch)

    def test_unknown_requirement_key_is_rejected(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        self.queue_honest_round()

        def patch(payload):
            payload["satisfied"] = ["repo_public", "made_up_key"]
            payload["missing"] = []

        self.assert_rejected_without_state_change(contract, milestone_id, patch)

    def test_key_listed_as_satisfied_and_missing_is_rejected(self):
        contract = self.deploy()
        milestone_id = self.register(contract, requirements=REQUIREMENTS_TWO_ADVISORY)
        nondet.set_page(URL, PAGE)
        self.answer(["repo_public", "readme_quality"], 95)
        self.answer(["repo_public", "readme_quality"], 95)

        def patch(payload):
            # same length as the requirement list, but overlapping and short a key
            payload["satisfied"] = ["repo_public", "readme_quality"]
            payload["missing"] = ["repo_public"]

        self.assert_rejected_without_state_change(contract, milestone_id, patch)

    def test_verified_claim_with_score_below_min_score_is_rejected(self):
        """The reviewer's example: verdict VERIFIED, score within tolerance of the
        validator's own score, but the leader's own score is under min_score."""
        contract = self.deploy()
        milestone_id = self.register(contract, min_score=92)
        self.queue_honest_round(leader_score=95, validator_score=95)

        def patch(payload):
            payload["score"] = 85  # |85 - 95| = 10, inside SCORE_TOLERANCE

        self.assert_rejected_without_state_change(contract, milestone_id, patch)

    def test_rejected_claim_whose_own_fields_derive_verified_is_rejected(self):
        contract = self.deploy()
        milestone_id = self.register(contract, min_score=90)
        # leader's honest analysis passes; the validator's own analysis lands at 88
        # and therefore also derives REJECTED, so only the payload's own
        # inconsistency can expose the contradiction.
        self.queue_honest_round(leader_score=95, validator_score=88)

        def patch(payload):
            payload["verdict"] = "REJECTED"

        self.assert_rejected_without_state_change(contract, milestone_id, patch)

    def test_verified_claim_with_a_literal_string_still_missing_is_rejected(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        self.queue_honest_round()

        def patch(payload):
            payload["tokens_found"] = []
            payload["tokens_missing"] = ["Apache-2.0"]

        self.assert_rejected_without_state_change(contract, milestone_id, patch)


class LifecycleTests(Base):
    def _verify(self, contract, milestone_id):
        nondet.set_page(URL, PAGE)
        self.answer(["repo_public", "readme_quality"], 95)
        self.answer(["repo_public", "readme_quality"], 95)
        return self.evaluate(contract, milestone_id)

    def test_accept_requires_creator_and_verified_state(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        message.reset(CREATOR)
        with self.assertRaises(vm.UserError):
            contract.accept(milestone_id)

        self._verify(contract, milestone_id)
        with self.assertRaises(vm.UserError) as ctx:
            message.reset(BOB)
            contract.accept(milestone_id)
        self.assertIn("only the creator", str(ctx.exception.data))

        message.reset(CREATOR)
        accepted = contract.accept(milestone_id)
        self.assertEqual(accepted["state"], mod.SETTLED)
        self.assertEqual(contract.get_stats()["settled_total"], 1)

        proof = contract.get_proof(milestone_id)
        self.assertTrue(proof["verified"])
        self.assertTrue(proof["settled"])

    def test_dispute_marks_record_superseded_and_reopens(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        self._verify(contract, milestone_id)

        message.reset(CREATOR)
        disputed = contract.dispute(milestone_id, "The linked page is not the deliverable.")
        self.assertEqual(disputed["milestone"]["state"], mod.DISPUTED)
        self.assertEqual(disputed["superseded_record"], "ms-1#0")
        self.assertTrue(contract.get_record(milestone_id, 0)["superseded"])

        nondet.set_page(URL_2, PAGE)
        self.answer(["repo_public", "readme_quality"], 95)
        self.answer(["repo_public", "readme_quality"], 95)
        again = self.evaluate(contract, milestone_id, url=URL_2)
        self.assertEqual(again["verdict"], "VERIFIED")

    def test_dispute_window_closes(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        self._verify(contract, milestone_id)

        CLOCK.offset = mod.DISPUTE_WINDOW_SECONDS + 60
        message.reset(CREATOR)
        with self.assertRaises(vm.UserError) as ctx:
            contract.dispute(milestone_id, "Too late to object to this evidence.")
        self.assertIn("dispute window has closed", str(ctx.exception.data))

    def test_dispute_requires_a_reason_and_only_creator(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        self._verify(contract, milestone_id)

        message.reset(CREATOR)
        with self.assertRaises(vm.UserError):
            contract.dispute(milestone_id, "short")

        message.reset(BOB)
        with self.assertRaises(vm.UserError) as ctx:
            contract.dispute(milestone_id, "Not the creator, so this must fail.")
        self.assertIn("only the creator", str(ctx.exception.data))

    def test_cancel_rules(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        message.reset(CREATOR)
        cancelled = contract.cancel(milestone_id, "Scope dropped")
        self.assertEqual(cancelled["milestone"]["state"], mod.CANCELLED)
        self.assertEqual(contract.get_stats()["cancelled_total"], 1)

        second = self.register(contract)
        nondet.set_page(URL, PAGE)
        self.answer(["repo_public", "readme_quality"], 95)
        self.answer(["repo_public", "readme_quality"], 95)
        message.reset(BOB)
        contract.evaluate(second, URL)
        message.reset(CREATOR)
        with self.assertRaises(vm.UserError) as ctx:
            contract.cancel(second, "changed my mind")
        self.assertIn("only an open milestone", str(ctx.exception.data))

    def test_transfer_assignee(self):
        contract = self.deploy()
        milestone_id = self.register(contract)

        message.reset(CREATOR)
        moved = contract.transfer_assignee(milestone_id, CAROL)
        self.assertEqual(moved["assignee"], CAROL)

        nondet.set_page(URL, PAGE)
        with self.assertRaises(vm.UserError):
            self.evaluate(contract, milestone_id, who=BOB)

        self.answer(["repo_public", "readme_quality"], 95)
        self.answer(["repo_public", "readme_quality"], 95)
        result = self.evaluate(contract, milestone_id, who=CAROL)
        self.assertEqual(result["verdict"], "VERIFIED")


class ViewTests(Base):
    def test_config_and_stats_shape(self):
        contract = self.deploy()
        config = contract.get_config()
        self.assertEqual(config["name"], "MilestoneVerifier")
        self.assertEqual(config["owner"], CREATOR)
        self.assertIn("dispute_window_seconds", config["limits"])
        stats = contract.get_stats()
        for key in (
            "milestones_total",
            "verified_total",
            "rejected_total",
            "settled_total",
            "disputed_total",
            "cancelled_total",
            "records_total",
        ):
            self.assertIn(key, stats)

    def test_listing_pagination_and_state_filter(self):
        contract = self.deploy()
        for _ in range(5):
            self.register(contract)
        self.assertEqual(len(contract.list_milestones(0, 3)), 3)
        self.assertEqual(len(contract.list_milestones(3, 3)), 2)
        self.assertEqual(contract.list_milestones(-1, 100)[0]["milestone_id"], "ms-1")
        self.assertEqual(len(contract.list_by_state(mod.OPEN, 0, 10)), 5)
        with self.assertRaises(vm.UserError):
            contract.list_by_state("NOPE", 0, 10)

    def test_unknown_milestone_and_record(self):
        contract = self.deploy()
        with self.assertRaises(vm.UserError):
            contract.get_milestone("ms-404")
        milestone_id = self.register(contract)
        with self.assertRaises(vm.UserError):
            contract.get_record(milestone_id, 7)
        self.assertEqual(contract.get_latest_record(milestone_id), {})

    def test_evidence_lookup_rejects_bad_urls(self):
        contract = self.deploy()
        milestone_id = self.register(contract)
        self.assertFalse(contract.is_evidence_used(milestone_id, "http://github.com/a/b"))
        self.assertFalse(contract.is_evidence_used("ms-404", URL))


if __name__ == "__main__":
    unittest.main()
