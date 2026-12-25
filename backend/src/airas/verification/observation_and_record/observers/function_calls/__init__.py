"""関数の呼び出しの観測。実行の設定の language（observation_and_record/languages.py）ごとに、1 つのファイル。"""

from airas.verification.observation_and_record.observers.function_calls.python import (
    PythonCalls,
)
from airas.verification.observation_and_record.observers.function_calls.rust import (
    RustCalls,
)

FUNCTION_CALLS = {"python": PythonCalls, "rust": RustCalls}
