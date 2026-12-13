# MilestoneVerifier — web-evidenced milestone acceptance on GenLayer

An Intelligent Contract that decides whether a piece of work was actually delivered, by reading
the public evidence a contributor submits and reaching consensus on it — instead of trusting a
screenshot, a platform API, or a reviewer.

Built for the GenLayer v0.4 runner (`py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0`).

---

## 1. Problem & Motivation

Every bounty board, grant program, hackathon, and freelance contract ends with the same
question: **did the contributor deliver what was agreed?**

Today that question is answered by a human reviewer, by a platform's private database, or by
"trust me" screenshots. All three fail in the same way: the decision is not reproducible and it
is not auditable. When money or reputation depends on it, the decision should be a public,
re-derivable record.

GenLayer is the right place for this because the question is *adjudication*, not computation:

| The task | Where it belongs |
|---|---|
| Authorization, attempt budgets, URL allow-lists, duplicate evidence, state transitions | ordinary deterministic contract code |
| "Does this page show the work that was promised?" | non-deterministic block (web render + LLM) |
| "Did two independent validators reach the same decision from their own copy of the page?" | GenLayer's leader/validator consensus |
| The record of what was accepted, and why | contract storage, readable by anyone |

MilestoneVerifier is deliberately **not** a thin LLM wrapper. The language model is only asked to
answer per-requirement evidence questions. The pass/fail verdict is computed by the contract, so
no prompt — and no prompt injection inside an evidence page — can hand out a pass.

---

## 2. Architecture & State Machine

### States

```
                        evaluate() → pass
   OPEN ─────────────────────────────────────► VERIFIED ──accept()──► SETTLED
    │  ▲                                          │
    │  └──────────── evaluate() → fail ────┐      │ dispute()
    │                                      ▼      ▼
    └──────────────────────────────►  REJECTED   DISPUTED ──evaluate()──► (again)
                     cancel()  ▼
                            CANCELLED
```

| State | Meaning | Who can move it |
|---|---|---|
| `OPEN` | registered, accepting evidence | creator (`cancel`, `transfer_assignee`), contributor (`evaluate`) |
| `REJECTED` | the network rejected the evidence; attempts may remain | contributor (`evaluate`), creator (`cancel`) |
| `VERIFIED` | every mandatory requirement and every declared literal string was evidenced | creator (`accept`, `dispute`) |
| `DISPUTED` | the requester overrode a machine pass inside the appeal window | contributor (`evaluate` again) |
| `SETTLED` | requester signed off; this is the settlement trigger for a payout contract | terminal |
| `CANCELLED` | closed before ever passing | terminal |

`VERIFIED` and `SETTLED` are terminal for submissions, so a passing record can never be silently
replaced by later evidence. Only the requester can override a pass, only once per objection
budget, and only inside a 7-day window.

### Storage layout

Everything is a flat, keyed map plus O(1) counters. No nested storage generics, no unbounded
arrays, and every read is a single `TreeMap` lookup:

| Slot | Key | Value |
|---|---|---|
| `milestones` | `ms-1` | `Milestone` (creator, assignee, state, budgets, counters) |
| `requirements` | `ms-1#0` | `Requirement` (key, description, mandatory) |
| `records` | `ms-1#0` | `Record` (verdict, score, evidence url, excerpt, rationale, timestamps) |
| `used_evidence` | `ms-1#https://…` | `True` once a URL has been evaluated for that milestone |

Counters (`milestones_total`, `verified_total`, `rejected_total`, `settled_total`,
`disputed_total`, `cancelled_total`, `records_total`) make dashboards O(1) instead of O(n).

### Repository layout

```
contracts/milestone_verifier.py     the Intelligent Contract (single file, pinned runner)
tests/test_milestone_verifier.py    behaviour + consensus tests (runs with plain python3)
tests/test_contract_policy.py       static deployment-policy checks on the contract source
tests/support/genlayer/             in-process stand-in for the SDK used by the tests
```

---

## 3. Consensus & Equivalence Principle Design

### Why a custom leader/validator pair and not `strict_eq` or `prompt_comparative`

* `strict_eq` cannot be used: two nodes will never produce byte-identical prose from an LLM.
* `prompt_comparative` would ask a model to judge another model — a second layer of
  subjectivity over an already subjective answer.
* A custom validator lets the decision be **re-derived from evidence** and compared field by
  field with explicit rules, which is both stricter and easier to audit.

### What the model is allowed to decide

The leader asks the model for exactly one thing: a boolean per requirement, plus a 0–100 coverage
score and a short justification.

```json
{"requirements": {"repo_public": true, "readme_quality": false}, "score": 70, "rationale": "…"}
```

The verdict is then computed by contract code:

```
VERIFIED  ⇔  every mandatory requirement is true
          ∧  every creator-declared literal string is present in the rendered page
          ∧  coverage score ≥ the milestone's min_score
```

The model never sees a "verdict" field to fill in, and `_decide()` is the only place in the
contract that writes one. Requiring all three conditions means a model that is generous about a
requirement still cannot pass a page that is missing the declared proof strings, and a model that
is stingy cannot fail a page that clears the declared bar when validators disagree with it.

### Independent verification, layer by layer

Every validator **re-fetches the page and re-runs the extraction itself**, then compares:

| # | Check | Why |
|---|---|---|
| 1 | leader payload is a well-formed object | a malformed payload must not be persisted |
| 2 | the stored excerpt's first 160 chars appear in the validator's own render | the evidence record must be real, not leader-invented |
| 3 | the literal-string scan is identical | deterministic, so any difference means the page differed |
| 4 | `satisfied ∪ missing` is duplicate-free, disjoint and covers exactly the configured requirement keys | the audit record must be complete and consistent |
| 5 | every **mandatory** requirement judged the same way | decisions must not hinge on model mood |
| 6 | at most **one advisory** requirement may differ | tolerance for genuinely ambiguous nice-to-haves |
| 7 | the derived verdict is identical | the decision, not just the fields, must agree |
| 8 | the leader's own score, requirement matrix and literal scan derive the verdict it states | the record is written from the payload, so a `VERIFIED` record must not carry a score below `min_score`, a contradictory requirement list or a missing literal string |
| 9 | coverage score within **±12** | LLM scores drift; the decision still has to land the same side |
| 10 | a non-empty rationale exists | the record has to be readable by a human later |

If any check fails the validator returns `False`, GenLayer rotates to another leader, and if
consensus still cannot be reached the transaction ends undetermined — **no state changes, no
attempt consumed, no evidence burned**. That property is tested
(`test_mandatory_disagreement_fails_consensus_and_leaves_state_untouched`).

### Failure classification

Validators also have to agree about *failures*, so every `UserError` carries a class:

| Prefix | Meaning | Consensus rule |
|---|---|---|
| `[EXPECTED]` | business rule (bad input, wrong state, duplicate evidence) | exact match required |
| `[EXTERNAL]` | the page exists but has no usable content | exact match required |
| `[TRANSIENT]` | network/render failure | agree if both nodes hit a transient failure |
| `[LLM_ERROR]` | model returned garbage | always disagree → rotate to a new leader |

Without this, a transient fetch failure on one node would look like "reject" on another and the
network could converge on an arbitrary answer.

### Prompt-injection containment

An evidence page is hostile input. Four independent defences:

1. Page text is inserted between `<evidence_page>` delimiters and labelled untrusted data.
2. The schema has no free-form decision field — only booleans per fixed requirement key.
3. The literal-string gate is deterministic and cannot be talked out of.
4. Even a fully hijacked extraction only flips requirement booleans, and every mandatory boolean
   must be reproduced by each validator on its own fetch.

---

## 4. Contract API

### Write methods

| Method | Who | Effect |
|---|---|---|
| `register_milestone(title, criteria, requirements, evidence_domains, required_strings, min_score, max_attempts, assignee)` | anyone | creates a milestone, returns `"ms-N"` |
| `evaluate(milestone_id, evidence_url)` | assignee, or first claimant of an open milestone | runs consensus, stores a record, returns the verdict |
| `accept(milestone_id)` | creator | `VERIFIED → SETTLED` |
| `dispute(milestone_id, reason)` | creator | `VERIFIED → DISPUTED`, flags the record superseded, within 7 days, max 2 times |
| `transfer_assignee(milestone_id, assignee)` | creator | reassigns while no pass exists (`""` reopens it) |
| `cancel(milestone_id, reason)` | creator | closes a milestone that never passed |

`requirements` is one line per requirement:

```
repo_public | The repository is publicly accessible and contains a README
?readme_quality | The README explains the design and how to run the project
```

A leading `?` marks an **advisory** requirement (does not block a pass; up to 4 allowed); up to 10
requirements in total. `evidence_domains` is a comma-separated allow-list (`github.com,gitlab.com`,
up to 5); subdomains are accepted. `required_strings` is an optional comma-separated list (up to 6)
of literal strings the rendered page must contain — a licence name, a badge, a commit hash,
anything the requester considers proof. `min_score` is 0–100 and `max_attempts` is 1–5.

### Read methods

| Method | Returns |
|---|---|
| `get_milestone(id)` | summary: state, attempts, assignee, can_submit, … |
| `get_requirements(id)` | ordered requirement list with `mandatory` flags |
| `get_record(id, seq)` / `list_records(id, limit)` / `get_latest_record(id)` | audit trail, newest first |
| `get_proof(id)` | one call for integrators: requirements + latest record + `verified`/`settled` + budgets left |
| `list_milestones(offset, limit)` / `list_by_state(state, offset, limit)` | paginated discovery (limit capped at 25) |
| `is_evidence_used(id, url)` | duplicate check before wasting a transaction |
| `get_stats()` / `get_config()` | counters and the contract's own limits |

Errors are `gl.vm.UserError` with a classified message, so a client can distinguish
"you did something invalid" from "the page failed to load" from "consensus did not agree".

---

## 5. Example Walkthrough

A grant program wants to pay 500 GEN for a public reference implementation.

```python
# 1. The program registers the milestone. It is open to any contributor.
mid = contract.register_milestone(
    title="Reference implementation of the milestone verifier",
    criteria="A public repository with a README, an MIT licence and passing tests.",
    requirements=(
        "repo_public | The repository is publicly reachable and has a README\n"
        "?tests_shown | Test output or CI status is visible\n"
    ),
    evidence_domains="github.com",
    required_strings="MIT License",
    min_score=70,
    max_attempts=3,
    assignee="",
)

# 2. A contributor submits evidence. The first submission claims the milestone.
contract.evaluate(mid, "https://github.com/alice/milestone-verifier")
# → {"verdict": "VERIFIED", "record_id": "ms-1#0", "score": 92, "missing": [], "attempts_left": 2}
#   The record now holds: the URL, host, score, satisfied/missing requirement keys,
#   a 520-char excerpt of the page, the rationale, and the timestamp.

# 3. The program either accepts (settlement trigger) or disputes inside the window.
contract.accept(mid)                       # → SETTLED
# or
contract.dispute(mid, "The linked page is the mirror, not the deliverable.")

# 4. A payout contract only has to read one method.
proof = contract.get_proof(mid)
if proof["settled"]:
    payout.release(mid, contributor)
```

A rejected attempt keeps its record and its reason on chain:

```
{"verdict": "REJECTED", "score": 45,
 "missing": ["repo_public"], "tokens_missing": ["MIT License"],
 "rationale": "The page lists a README but no licence file and no public access indicator."}
```

Re-submitting the same URL is refused deterministically (`this evidence url was already
evaluated`), so a contributor cannot burn attempts on the same page, and a requester can see
exactly which URL produced which verdict.

---

## 6. Security, Trust Boundaries & Limitations

**Non-custodial by design.** The contract never holds or moves funds. It produces a verifiable
`VERIFIED`/`SETTLED` record; paying out is a separate, explicit step for an escrow or payout
contract. That keeps the adjudication layer auditable without putting value at risk in a
contract whose job is judgement.

**What the contract does enforce**

* Only the assignee — or the first claimer of an open milestone — can submit evidence.
* The creator can never submit evidence to their own milestone (no self-dealing).
* Evidence must be `https`, on an allow-listed domain or its subdomain, with a concrete path.
* Evidence URLs are normalized on the scheme and the host only (both lower-cased, a leading
  `www.` dropped). The port, path, query and fragment — including a trailing slash — are kept
  exactly as submitted for fetching, storage and duplicate detection, because those parts are
  case-sensitive and two spellings of one host can render two different pages.
* The same URL cannot be evaluated twice for a milestone.
* Attempt budgets are hard caps, and terminal states accept no new evidence.
* Only the creator can accept, dispute, cancel or reassign.
* Disputes are time-boxed (7 days after the decision) and budgeted (2 per milestone).
* Every state change stamps `updated_at`; every record stamps `checked_at`, both from the
  transaction clock, which is identical on every validator.

**What it cannot do**

* *Judge private or login-only evidence.* The page must be publicly renderable; a paywalled page
  fails as `[EXTERNAL]`.
* *Verify a page's honesty.* It verifies that the *page* evidences the requirement. A convincing
  fake page passes. Mitigation: require evidence on domains the requester trusts, and declare
  literal strings (licence name, contract address, commit hash) that are expensive to fake in the
  right place.
* *Remove model subjectivity entirely.* Requirement granularity is the real lever: "the repo has
  a README" is far more stable across models than "the code is good". The contract bounds the
  damage (all-or-nothing mandatory checks, score tolerance, derived verdict) but the requester
  still has to write checkable criteria.
* *Follow a moving page.* If the page changes between the leader's and a validator's fetch, the
  excerpt anchor or the literal scan can disagree and the round fails. That is intentional: the
  same strictness that rejects drift also rejects a page swapped mid-verification.
* *Custody funds, pay bounties, or split rewards.* Out of scope on purpose.

**Cost notes.** Page text is truncated to 12,000 characters before prompting, the record stores
only a 520-character excerpt (not the page), and no list is iterated without a hard cap, so
storage and compute stay proportional to the milestone count rather than to page size.

---

## 7. Testing

```bash
cd genlayer-milestone-verifier
python3 -m unittest discover -s tests -v      # 60 tests
```

The suite runs against `tests/support/genlayer`, a small in-process stand-in for the SDK that
implements `gl.contract.Contract`, `gl.storage.TreeMap`, `gl.vm.run_nondet`, `gl.message`,
`gl.nondet.web` and `gl.nondet.exec_prompt`. Web pages and model answers are queued by the test,
which is what makes the consensus rules testable without a network:

```python
nondet.set_page(URL, [PAGE, PAGE_DRIFTED])        # validator sees a different render
nondet.queue_llm({"satisfied": ["repo_public"], "score": 95})   # leader
nondet.queue_llm({"satisfied": [], "score": 95})                # validator disagrees
```

Coverage highlights:

| Area | Tests |
|---|---|
| Registration and validation (title, requirement DSL, domains, tokens, budgets, assignee) | `RegistrationTests`, `UrlValidationTests` |
| Evidence URL normalization: scheme/host case folding, preserved path/query case, preserved trailing slash, port handling, dedupe | `UrlValidationTests`, `EvidenceUrlNormalizationTests` |
| State machine: pass, fail, resubmit, claim, terminal states, budgets, duplicate evidence | `EvaluationTests` |
| Consensus: mandatory disagreement, advisory tolerance, score drift, excerpt anchoring, malformed output, transient failure | `ConsensusTests` |
| Leader payload audit: duplicate / unknown / overlapping requirement keys, `VERIFIED` claims contradicted by the payload's own score or literal scan, and the reverse | `LeaderPayloadAuditTests` |
| Lifecycle: accept, dispute (+window, +budget), cancel, reassign | `LifecycleTests` |
| Views, pagination, stats, proofs | `ViewTests` |
| Deployment policy: pinned runner, single contract class, storage-safe annotations, forbidden imports, no `self` inside non-deterministic blocks, classified errors | `test_contract_policy.py` |

### Review fixes in 1.0.1 (2026-12-13)

Two Steward findings were addressed; each has tests that fail against 1.0.0 and pass now.

1. **Case-sensitive evidence URLs.** `_check_evidence_url` no longer lower-cases the whole URL or
   strips trailing slashes. Only the scheme and the host are normalized; the port, path, query,
   fragment and any trailing slash are preserved byte for byte and that exact string is fetched,
   stored in `Record.evidence_url` and used as the `used_evidence` key.
2. **Leader payload audit.** `validator_fn` now requires `satisfied` and `missing` to be free of
   duplicates, mutually disjoint and an exact cover of the configured requirement keys, and
   re-derives the verdict from the leader's own fields (its score, its requirement matrix and its
   literal scan) with the same `_decide()` used everywhere else. A payload that claims `VERIFIED`
   with a score below `min_score`, a missing mandatory key or an absent literal string — or the
   reverse — is rejected even when the validator agrees on the core verdict, so no
   self-contradictory record can be persisted.

### Verification status (as of 2026-12-13, contract 1.0.1)

* `python3 -m unittest discover -s tests` → **60 tests, OK**.
* `genvm-lint lint contracts/milestone_verifier.py` → **passed** (3 AST safety checks).
* Studio dry-run (`gen_getContractSchemaForCode` against `studio.genlayer.com/api`) → schema
  returned with no error, see the commit message for the exact call.
* Runner pin `kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0` was confirmed against
  `genvm-manager v0.6.0-rc19`, `executor/v0.4.0/data/all.json`, where it is the current
  `py-genlayer` runner for the v0.4 executor line.
* `genvm-lint validate` (SDK-level semantic validation) could not run in the authoring
  environment: it downloads a GenVM bundle whose release predates the v0.4 runner, and the
  universal bundle exceeds the sandbox download limit. Run it locally for a second opinion:

  ```bash
  pip install genvm-linter
  GENVM_VERSION=<release that ships the v0.4 runner> genvm-lint check contracts/milestone_verifier.py
  genvm-lint schema contracts/milestone_verifier.py --output abi.json
  ```

* This contract has **not** been deployed to Studio or Testnet Bradbury from this repository.

---

## 8. Deploying

1. Dry-run the pin and the API on Studio (imports the contract, sends no transaction):

   ```bash
   curl -s https://studio.genlayer.com/api -H 'content-type: application/json' \
     -d "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"gen_getContractSchemaForCode\",\"params\":[\"0x$(xxd -p contracts/milestone_verifier.py | tr -d '\n')\"]}"
   ```

2. Deploy the file as-is. `__init__` takes no arguments; the deployer becomes `owner` (an
   informational field — every milestone carries its own creator).

3. Register a milestone and call `get_config()` to confirm the limits you expect.

`genvm-lint schema` prints the ABI the contract exposes, which is the quickest way to check a
client integration without deploying.

---

## 9. License

MIT. See [LICENSE](LICENSE).
