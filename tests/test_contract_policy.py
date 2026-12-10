"""Static policy checks on the contract source.

These encode the deployment rules that a bad edit would silently break: the
runner pin, the single-contract-class rule, storage-safe field types, forbidden
imports, and the rule that non-deterministic blocks must not touch storage.

They are cheap and run before any behaviour tests, so a regression in the
contract file fails fast with a clear message.

Run with:  python3 -m unittest discover -s tests -v
"""

import ast
import json
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CONTRACT_PATH = os.path.join(HERE, "..", "contracts", "milestone_verifier.py")

ALLOWED_RUNNER_PREFIX = "py-genlayer:"
BANNED_RUNNERS = ("py-genlayer:test", "py-genlayer:latest", "py-genlayer:")
FORBIDDEN_IMPORTS = ("os", "sys", "random", "time", "subprocess", "socket", "urllib", "requests")
ALLOWED_SCALARS = {"str", "bool", "bytes", "Address", "bigint"}
NONDET_HELPERS = {"_fetch_page", "_analyze", "leader_fn", "validator_fn"}


class _NondetVisitor(ast.NodeVisitor):
    """Collects gl.nondet.* uses that happen outside the allowed helpers."""

    def __init__(self):
        self.stack = []
        self.offenders = []

    def visit_FunctionDef(self, node):
        self.stack.append(node.name)
        self.generic_visit(node)
        self.stack.pop()

    def visit_Attribute(self, node):
        text = ast.unparse(node)
        if text.startswith("gl.nondet.") and not (set(self.stack) & NONDET_HELPERS):
            self.offenders.append(text)
        self.generic_visit(node)


def read_source():
    with open(CONTRACT_PATH, "r", encoding="utf-8") as handle:
        return handle.read()


def parse_tree():
    return ast.parse(read_source())


def contract_class(tree):
    for mode in tree.body:
        if isinstance(mode, ast.ClassDef):
            for base in mode.bases:
                if ast.unparse(base).endswith("Contract"):
                    return mode
    return None


class HeaderTests(unittest.TestCase):
    def test_runner_pin_is_a_concrete_v04_runner(self):
        lines = read_source().split("\n")
        self.assertEqual(lines[0].strip(), "# v0.4.0")

        header = {}
        for line in lines[1:]:
            if not line.startswith("#"):
                break
            header.update(json.loads(line.lstrip("# ").strip()))

        depends = header.get("Depends", "")
        self.assertTrue(depends.startswith(ALLOWED_RUNNER_PREFIX), depends)
        self.assertNotIn(depends, BANNED_RUNNERS)
        runner_hash = depends.split(":", 1)[1]
        self.assertEqual(len(runner_hash), 52, "runner hash must be a full pinned hash")
        self.assertTrue(runner_hash.isalnum(), runner_hash)

    def test_no_mutable_runner_alias_anywhere(self):
        source = read_source().lower()
        for banned in ("py-genlayer:test", "py-genlayer:latest"):
            self.assertNotIn(banned, source)


class StructureTests(unittest.TestCase):
    def setUp(self):
        self.tree = parse_tree()

    def test_exactly_one_contract_class(self):
        contracts = []
        for node in self.tree.body:
            if isinstance(node, ast.ClassDef):
                for base in node.bases:
                    text = ast.unparse(base)
                    if text.endswith("Contract"):
                        contracts.append(node.name)
        self.assertEqual(contracts, ["MilestoneVerifier"])

    def test_public_methods_are_decorated_and_constructor_is_not(self):
        contract = contract_class(self.tree)
        self.assertIsNotNone(contract)
        public = 0
        for node in contract.body:
            if not isinstance(node, ast.FunctionDef):
                continue
            decorators = [ast.unparse(d) for d in node.decorator_list]
            if node.name == "__init__":
                self.assertEqual(decorators, [], "__init__ must stay private")
                continue
            if node.name.startswith("_"):
                self.assertEqual(decorators, [], "helpers must stay private: " + node.name)
                continue
            self.assertTrue(
                any(d in ("gl.public.view", "gl.public.write") for d in decorators),
                "public method without a gl.public decorator: " + node.name,
            )
            public += 1
        self.assertGreaterEqual(public, 10)

    def test_imports_are_sandbox_safe(self):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertNotIn(alias.name.split(".")[0], FORBIDDEN_IMPORTS, alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".")[0]
                self.assertNotIn(root, FORBIDDEN_IMPORTS, node.module)

    def test_storage_fields_use_storage_types(self):
        contract = contract_class(self.tree)
        self.assertIsNotNone(contract)
        seen = 0
        for node in contract.body:
            if not isinstance(node, ast.AnnAssign):
                continue
            annotation = ast.unparse(node.annotation)
            seen += 1
            ok = (
                annotation in ALLOWED_SCALARS
                or annotation.startswith("u")
                or annotation.startswith("i")
                or annotation.startswith("TreeMap[")
                or annotation.startswith("DynArray[")
            )
            self.assertTrue(ok, "unexpected storage annotation: " + annotation)
            self.assertFalse(annotation in ("int", "list", "dict", "float"), annotation)
        self.assertGreaterEqual(seen, 8)

    def test_no_float_arithmetic_in_deterministic_code(self):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotEqual(node.func.id, "float", "float() is banned in contract code")


class NonDeterminismTests(unittest.TestCase):
    def setUp(self):
        self.tree = parse_tree()

    def test_nondet_blocks_never_touch_contract_storage(self):
        """Storage is unreachable inside a non-deterministic block, so a closure
        that reads self.* would fail at runtime on the network."""
        offenders = []
        for node in ast.walk(self.tree):
            if isinstance(node, ast.FunctionDef) and node.name in ("leader_fn", "validator_fn"):
                for inner in ast.walk(node):
                    if isinstance(inner, ast.Name) and inner.id == "self":
                        offenders.append(node.name)
                        break
                    if isinstance(inner, ast.Attribute) and isinstance(inner.value, ast.Name):
                        if inner.value.id == "self":
                            offenders.append(node.name)
                            break
        self.assertEqual(offenders, [], "non-deterministic block references self")

    def test_web_and_llm_calls_stay_inside_helper_functions(self):
        """gl.nondet.* must be reached from the leader/validator path only."""
        visitor = _NondetVisitor()
        visitor.visit(self.tree)
        self.assertEqual(visitor.offenders, [])

    def test_verdict_is_derived_by_code_not_by_the_model(self):
        source = read_source()
        self.assertIn("def _decide(", source)
        self.assertIn('"verdict": verdict', source)
        # the leader must never return a verdict field copied from model output
        self.assertNotIn('extraction["verdict"]', source)


class ErrorContractTests(unittest.TestCase):
    def test_every_raise_is_classified(self):
        tree = parse_tree()
        markers = ("[EXPECTED]", "[EXTERNAL]", "[TRANSIENT]", "[LLM_ERROR]")
        constants = ("ERROR_EXPECTED", "ERROR_EXTERNAL", "ERROR_TRANSIENT", "ERROR_LLM")
        for node in ast.walk(tree):
            if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
                text = ast.unparse(node)
                self.assertIn("UserError", text, text)
                classified = any(m in text for m in markers) or any(
                    c in text for c in constants
                )
                self.assertTrue(classified, "unclassified error: " + text[:120])


if __name__ == "__main__":
    unittest.main()
