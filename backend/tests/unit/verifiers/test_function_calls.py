"""言語ごとの、関数の呼び出しの観測のまとめ方の確かめ。プロセスは動かさない。"""

from airas.verification.observation_and_record.observers import function_calls


class Observer:
    """停止を渡すと、決めたとおりに、呼び出しの始まりか終わりを記録する観測。"""

    ENVIRONMENT: dict[str, str] = {}
    name = ""

    def __init__(self, code_paths, named, start, events, stops, calls):
        self.calls, self.open = calls, []

    def observes(self, process):
        return True

    def innermost(self, thread):
        return self.open[-1] if self.open else None

    def on_breakpoint(self, thread):
        language, step = thread.split()
        if language != self.name:
            return None
        if step == "returns":
            self.open.pop()
        else:
            self.calls.append({"function": step, "parent": self.innermost(thread)})
            self.open.append(len(self.calls) - 1)
        return 0

    def current_function(self, thread):
        return self.calls[self.open[-1]]["function"] if self.open else None

    def finish(self):
        own = any(call["function"].startswith(self.name) for call in self.calls)
        return {"calls": self.calls if own else None, f"{self.name}Extra": []}


def observed(monkeypatch, *steps):
    observers = {n: type(n, (Observer,), {"name": n}) for n in ("python", "rust")}
    monkeypatch.setattr(function_calls, "FUNCTION_CALLS", observers)
    monkeypatch.setattr(function_calls, "process_of", lambda thread: 1)
    calls = function_calls.FunctionCalls(["rust", "python"], [], set(), "/", [], None)
    current = []
    for step in steps:
        assert calls.on_breakpoint(step) == 0
        current.append(calls.current_function(step))
    return calls.finish(), current


def test_calls_of_two_languages_are_in_one_list_with_their_parents(monkeypatch):
    record, current = observed(
        monkeypatch,
        "rust rust.main",
        "python python.load",
        "rust rust.inner",
        "rust returns",
        "python returns",
        "rust rust.score",
    )
    assert [(call["function"], call["parent"]) for call in record["calls"]] == [
        ("rust.main", None),
        ("python.load", 0),
        ("rust.inner", 1),
        ("rust.score", 0),
    ]
    assert current == [
        "rust.main",
        "python.load",
        "rust.inner",
        "python.load",
        "rust.main",
        "rust.score",
    ]
    assert record["unobservedLanguages"] == []
    assert {"pythonExtra", "rustExtra"} <= record.keys()


def test_a_language_that_was_never_observed_leaves_no_calls(monkeypatch):
    record, _ = observed(monkeypatch, "rust rust.main")
    assert record["calls"] is None
    assert record["unobservedLanguages"] == ["python"]
