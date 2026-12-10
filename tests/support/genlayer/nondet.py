"""Non-deterministic inputs: web rendering and LLM prompts.

Both are replaced by queues the test controls:

    nondet.set_page(url, text)                 # or a list, for drift between calls
    nondet.queue_llm({"satisfied": ["repo_public"], "score": 90})
    nondet.queue_llm({"raw": "not json"})      # malformed model output
    nondet.reset()
"""

import re

REQUIREMENT_LINE = re.compile(r"^- ([a-z0-9_]+) \| (mandatory|advisory) \| ", re.MULTILINE)


class _Backend:
    def __init__(self):
        self.pages = {}
        self.llm_queue = []
        self.web_calls = []
        self.llm_calls = []

    def reset(self):
        self.pages = {}
        self.llm_queue = []
        self.web_calls = []
        self.llm_calls = []

    def set_page(self, url, response):
        self.pages[url] = response

    def queue_llm(self, response):
        self.llm_queue.append(response)

    def render(self, url):
        self.web_calls.append(url)
        if url not in self.pages:
            raise RuntimeError("mock web: no page registered for " + url)
        page = self.pages[url]
        if isinstance(page, list):
            if len(page) > 1:
                return page.pop(0)
            return page[0]
        return page

    def next_llm(self):
        if not self.llm_queue:
            raise RuntimeError("mock llm: no queued response (call nondet.queue_llm)")
        item = self.llm_queue.pop(0)
        return item


backend = _Backend()


def reset():
    backend.reset()


def set_page(url, response):
    backend.set_page(url, response)


def queue_llm(response):
    backend.queue_llm(response)


def render_calls():
    return list(backend.web_calls)


def _expand(instruction, prompt):
    """Turn a short instruction into the JSON object the contract expects.

    {"satisfied": [...], "score": 90, "rationale": "..."} is expanded against the
    requirement keys actually present in the prompt, so tests never have to keep
    a second copy of the requirement list.
    """
    if not isinstance(instruction, dict):
        return instruction
    if "raw" in instruction:
        return instruction["raw"]
    keys = REQUIREMENT_LINE.findall(prompt)
    satisfied = instruction.get("satisfied", [])
    requirements = {}
    for key, _kind in keys:
        requirements[key] = key in satisfied
    return {
        "requirements": requirements,
        "score": instruction.get("score", 100),
        "rationale": instruction.get("rationale", "evidence reviewed against the stated requirements"),
    }


def _render(url, *, wait_after_loaded=None, mode="text"):
    return backend.render(url)


def _get(url, **kwargs):
    return backend.render(url)


def _exec_prompt(prompt, response_format=None):
    backend.llm_calls.append(prompt)
    return _expand(backend.next_llm(), prompt)


class _Web:
    render = staticmethod(_render)
    get = staticmethod(_get)


class _Nondet:
    web = _Web()
    exec_prompt = staticmethod(_exec_prompt)
    reset = staticmethod(reset)
    set_page = staticmethod(set_page)
    queue_llm = staticmethod(queue_llm)
    render_calls = staticmethod(render_calls)


nondet = _Nondet()
