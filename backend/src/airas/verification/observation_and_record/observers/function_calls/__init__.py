"""関数の呼び出しの観測。実行の設定の languages（observation_and_record/languages.py）の言語ごとに、1 つのファイル。"""

from airas.verification.observation_and_record.observers.function_calls.python import (
    PythonCalls,
)
from airas.verification.observation_and_record.observers.function_calls.rust import (
    RustCalls,
)
from airas.verification.observation_and_record.observers.ptrace import (
    Stops,
    process_of,
)

FUNCTION_CALLS = {"python": PythonCalls, "rust": RustCalls}


def observer_environment(languages: list[str]) -> dict[str, str]:
    """実験を起動するときに足す環境変数。"""
    return {
        name: value
        for language in languages
        for name, value in FUNCTION_CALLS[language].ENVIRONMENT.items()
    }


class FunctionCalls:
    """1 回の実行の、関数の呼び出しの記録。言語ごとの観測を同時に動かし、呼び出しを 1 つの並び（calls）に、始まった順に入れる。"""

    def __init__(
        self,
        languages: list[str],
        code_paths: list[str],
        named: set[str],
        start: str,
        events: list[dict],
        stops: Stops,
    ):
        self.calls: list[dict] = []
        self.observers = {
            language: FUNCTION_CALLS[language](
                code_paths, named, start, events, stops, self.calls
            )
            for language in languages
        }

    def on_write(self, thread: int, path: str, address: int, size: int) -> bool:
        return any(
            observer.on_write(thread, path, address, size)
            for observer in self.observers.values()
        )

    def on_exec(self, thread: int) -> None:
        for observer in self.observers.values():
            observer.on_exec(thread)

    def on_breakpoint(self, thread: int) -> int | None:
        for observer in self.observers.values():
            known = len(self.calls)
            deliver = observer.on_breakpoint(thread)
            if deliver is None:
                continue
            for call in self.calls[known:]:
                # 別の言語の関数の中から、同じスレッドで呼ばれたときは、その関数が外側
                outer = [call["parent"]] + [
                    other.innermost(thread)
                    for other in self.observers.values()
                    if other is not observer
                ]
                call["parent"] = max(
                    (number for number in outer if number is not None), default=None
                )
            return deliver
        return None

    def current_function(self, thread: int) -> str | None:
        """スレッドが今、実行している関数。実験コードの中の、一番内側の呼び出し。"""
        process = process_of(thread)
        # どの言語のものか分からないプロセスは、すべての観測に聞く
        asked = [o for o in self.observers.values() if o.observes(process)] or list(
            self.observers.values()
        )
        found = [
            (name, observer.innermost(thread))
            for observer in asked
            if (name := observer.current_function(thread))
        ]
        return max(
            found, key=lambda f: -1 if f[1] is None else f[1], default=(None, None)
        )[0]

    def finish(self) -> dict:
        """呼び出しの記録（calls）と、観測できなかった言語と、言語ごとに見られなかった関数。1 つでも観測できなかった言語があれば、calls は None。"""
        finished = {
            language: observer.finish() for language, observer in self.observers.items()
        }
        unobserved = [
            language for language, found in finished.items() if found["calls"] is None
        ]
        return {
            key: value for found in finished.values() for key, value in found.items()
        } | {
            "calls": None if unobserved else self.calls,
            "unobservedLanguages": unobserved,
        }
