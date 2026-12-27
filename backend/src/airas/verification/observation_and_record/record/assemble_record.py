"""Lean に渡す記録（Record）の、組み立て。artifact と、artifact の外の事実（GitHub の記録、宣言の commit）を集めるだけで、検証はしない。
Lean 以外の検証器の結果の欄（constants.CHECK_FIELDS）は検証の流れ（entrypoints/verify_experiment.py）が作り、記録の全体は write が verification/values.json に書く（Lean の判定が読む）。

値の取り方（記録の型の説明は、ML研究の信頼性条件の Record）:
- 呼び出し（calls）は、OS の観測の記録の、実験コードの関数の呼び出し。関数の名前は「ファイルの名前.関数の名前」。
  process は、呼び出しが起きたプロセス。order は、OS の観測の記録での、呼び出しの番号（始まった順）。argumentsRead は、OS の観測が引数を読めたか。
- プロセス（processes）は、OS の観測の記録の、実験のプロセスと子孫のプロセス（スレッドは入らない）。起動と終了の時点は、それまでに始まった呼び出しの数。
  引数のうち、値が数、文字列、真偽、None のものは設定値（JSON の表記）。ほかは、渡された値（並びは要素に分ける）。
  戻り値も、並びは要素に分ける。（列の名前、値）の組の並びは、表や辞書の 1 行として分けない（項目の名前と、値の並びの SHA-256 を持つ）。
  読んだファイル（中身をすべて読んだもの）と書いたファイルは、その呼び出しの間に、その関数が読み書きしたもの。
- メモリの値の場所は「memory」。中身（SHA-256、数、項目の名前）で追う。関数の入口の検査（pydantic など）で値が写し直されても、同じ値として追える。
  中身を読めない値（辞書やオブジェクト、それを含む並び）の場所は「memory@<アドレス>」。同じオブジェクトだけが同じ値になる。
- 行（rows）は、行ごとの SHA-256 を持つメモリの値（numpy の配列）の、中身の SHA-256 と、行の SHA-256。
- モデルの構造（modelStructures）は、呼び出しの引数と戻り値の torch のモデルの、重みの SHA-256 ごとの層（型の名前と、整数の属性の値）。
- シードと乱数生成器（呼び出しの seed と generator）は、引数 seed を受けて乱数生成器を返した呼び出しから取り、その生成器（アドレス）を受け取った呼び出しに入れる。
- ファイルの値の場所は、リポジトリの一番上からのパス。中身の SHA-256 は、artifact の実験の出力（outputs/）か、データの用意の記録から取る。
- やりとり（exchanges）は、中継の記録。送った関数は、リクエストのプロンプトと同じ中身のファイルを読んだ呼び出しの関数。
  推論サーバーの kind が vllm なら、サンプリングの設定値、シード、テンプレートを当てた後のプロンプトは、サーバーのログの、応答と同じ id の行から取る。
  切り詰めは、プロンプトと出力のトークンの数の和が、コンテキスト長に達したか。
- 別の計算機での実行（remoteRun）は、runner が書いた remote_run.json。宣言した commit の中身（tree）は、ここで計算する。
値が取れなかった欄は、その欄の行が成り立たない値にし、理由を verification/values_errors.json に残す。
"""

import ast
import hashlib
import io
import json
import re
import tarfile
from fractions import Fraction
from pathlib import Path

import jinja2.sandbox

from airas.infra import local_git
from airas.infra.github_client import GithubClient, GithubClientFatalError
from airas.verification import declarations
from airas.verification._shared import declared_specification
from airas.verification._shared.execution_config import execution_config
from airas.verification._shared.row_hash import row_sha256
from airas.verification.constants import (
    AGENT_LOG_BRANCH,
    CODE_FILE,
    ENVIRONMENT_FILE,
    INFERENCE_SERVER_FILE,
    INFERENCE_SERVER_LOG_FILE,
    LITERATURE_FILE,
    LLM_EXCHANGES_FILE,
    METRICS_FILE,
    OBSERVED_OPERATIONS_FILE,
    PREPARED_FILE,
    RELIABILITY_CONDITIONS,
    REMOTE_RUN_FILE,
    REPOSITORY_COMMIT_FILE,
    USAGE_FILE,
    VALUES,
    VALUES_ERRORS,
)
from airas.verification.observation_and_record.observers.agent_log_hook import LOGS
from airas.verification.observation_and_record.record import _artifacts
from airas.verification.observation_and_record.targets import literature

EMPTY = hashlib.sha256(b"").hexdigest()
SCALARS = ("NoneType", "bool", "int", "float", "str")
# 乱数生成器の型の名前（OS の観測が読む型の名前）
GENERATORS = (
    "numpy.random._generator.Generator",
    "numpy.random.mtrand.RandomState",
    "torch._C.Generator",
)
# OS の観測の記録のうち、書く操作
WRITE_OPERATIONS = {"open", "write", "truncate", "rename", "unlink"}


def lean_structures() -> dict[str, list[tuple[str, str]]]:
    """ML研究の信頼性条件の、構造体の欄の名前と型（宣言の順）。"""
    structures: dict[str, list[tuple[str, str]]] = {}
    current: list[tuple[str, str]] | None = None
    for line in (
        (RELIABILITY_CONDITIONS / "MlReliabilityConditions" / "Types.lean")
        .read_text(encoding="utf-8")
        .splitlines()
    ):
        if match := re.match(r"structure (\w+) where$", line):
            current = structures.setdefault(match.group(1), [])
        elif current is not None and (match := re.match(r"  (\w+) : (.+)$", line)):
            current.append((match.group(1), match.group(2).strip()))
        elif current is not None and re.match(r"  /--.*-/$", line):
            continue
        else:
            current = None
    return structures


STRUCTURES = lean_structures()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _content(response) -> str:
    """OpenAI 互換の API のレスポンスの、最初の選択肢の文。無ければ空。"""
    try:
        return response["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        return ""


def _declaration_checksum(texts: list[str]) -> str:
    """宣言と主張のファイルの中身を、順につないだものの SHA-256。"""
    return hashlib.sha256("\0".join(texts).encode()).hexdigest()


def _plain(value: dict | None):
    """OS の観測が読んだ値を、Python の値に戻す。バイト列と配列は、中身の SHA-256。読めなかったものは None。"""
    if value is None:
        return None
    if value.get("type") in SCALARS:
        return value.get("value")
    if value.get("type") in ("list", "tuple") and "items" in value:
        return [_plain(item) for item in value["items"]]
    if "sha256" in value:
        return {"sha256": value["sha256"]}
    return None


def _readable(value: dict | None) -> bool:
    """中身を読めた値か（並びは、どの要素も）。"""
    if value is None:
        return True
    if value.get("type") in SCALARS:
        return "value" in value
    if value.get("type") in ("list", "tuple"):
        return "items" in value and all(_readable(item) for item in value["items"])
    return "sha256" in value


def _row_like(value: dict) -> bool:
    """（列の名前、値）の組の並び（表や辞書の 1 行）か。"""
    items = value.get("items")
    return (
        value.get("type") in ("list", "tuple")
        and bool(items)
        and all(
            item
            and item.get("type") == "tuple"
            and len(item.get("items", [])) == 2
            and item["items"][0]
            and item["items"][0].get("type") == "str"
            for item in items
        )
    )


def observed_value(value: dict | None) -> dict:
    """メモリの値 1 つの、記録の値（場所、SHA-256、数、項目の名前）。"""
    location, kind = MEMORY, (value or {}).get("type")
    if value is None:
        return {"location": location, "checksum": None, "number": None, "fields": []}
    if not _readable(value):
        return {
            "location": f"{location}@{value.get('address')}",
            "checksum": None,
            "number": None,
            "fields": [],
        }
    if kind in SCALARS and "value" in value:
        plain = value["value"]
        text = plain if kind == "str" else json.dumps(plain)
        number = (
            Fraction(repr(plain))
            if kind in ("int", "float")
            and plain == plain
            and abs(plain) != float("inf")
            else None
        )
        return {
            "location": location,
            "checksum": _sha(text.encode()),
            "number": number,
            "fields": [],
        }
    if kind == "bytes":
        return {
            "location": location,
            "checksum": value.get("sha256"),
            "number": None,
            "fields": [],
        }
    if _row_like(value):
        pairs = [_plain(item) for item in value["items"]]
        return {
            "location": location,
            "checksum": row_sha256([pair[1] for pair in pairs]),
            "number": None,
            "fields": [pair[0] for pair in pairs],
        }
    plain = _plain(value)
    checksum = value.get("sha256") or (
        _sha(json.dumps(plain, ensure_ascii=False, separators=(",", ":")).encode())
        if plain is not None
        else None
    )
    return {"location": location, "checksum": checksum, "number": None, "fields": []}


def _elements(value: dict | None) -> list[dict | None]:
    """値を、記録の値の並びにする。並び（表や辞書の 1 行でないもの）は、要素に分ける。"""
    if (
        value is not None
        and value.get("type") in ("list", "tuple")
        and "items" in value
        and not _row_like(value)
    ):
        return value["items"]
    return [value]


def _numbers(value: dict | None) -> list[tuple[str, Fraction]]:
    """値（行、または行の並び）の中の、（項目の名前、数）。読めない値は、例外。"""
    if value is None or not _readable(value):
        raise ValueError(f"入力の値が読めない: {value}")
    if _row_like(value):
        pairs = [_plain(item) for item in value["items"]]
        return [
            (name, Fraction(repr(number)))
            for name, number in pairs
            if isinstance(number, (int, float)) and not isinstance(number, bool)
        ]
    if value.get("type") in ("list", "tuple"):
        return [pair for item in value["items"] for pair in _numbers(item)]
    return []


def _arrays(arguments: dict) -> list[dict]:
    """引数（並びは要素に分ける）のうち、行ごとの SHA-256 を持つ値（配列）。"""
    return [
        item
        for value in arguments.values()
        for item in _elements(value)
        if item and "rows" in item
    ]


def model_structures(raw: list[dict]) -> list[tuple[str, list[dict]]]:
    """呼び出しの引数と戻り値（戻る時点の引数も）の torch のモデルの、重みの SHA-256 → 層。"""
    found = {
        item["sha256"]: [
            {"kind": layer["kind"], "size": layer["size"]} for layer in item["layers"]
        ]
        for original in raw
        for group in (
            original.get("arguments") or {},
            original.get("argumentsAfter") or {},
            {"": original.get("returned")},
        )
        for value in group.values()
        for item in _elements(value)
        if item and "layers" in item and "sha256" in item
    }
    return sorted(found.items())


def _text_values(value: dict | None) -> list[str]:
    """値の中の文字列（並びの中も）。取り出しの照合で、呼び出しに渡された文として使う。"""
    if value is None:
        return []
    if value.get("type") == "str" and "value" in value:
        return [value["value"]]
    return [text for item in value.get("items", []) for text in _text_values(item)]


def _event_range(call: dict) -> range:
    """呼び出しの間に記録した操作の、番号の範囲。"""
    return range(call.get("eventsBefore", 0), call.get("eventsAfter", 0))


def _is_read(event: dict) -> bool:
    """ファイルの中身を読んだか。一部だけでもよい。空のファイルは、開いて読めば 0 バイト。"""
    return event["operation"] == "read" and (
        event["bytesRead"] > 0 or event["size"] == 0
    )


class Builder:
    def __init__(
        self,
        client: GithubClient,
        repository: str,
        mode: str,
        run_id: int,
        connecting_path: str,
    ):
        """client は検証のプロセスの入口が作ったもの。run_id は、検証を起動した実験の run の番号。connecting_path は、工程をつなぐ部分のファイル（LLM as a judge が読む）。"""
        self.client, self.repository, self.mode = client, repository, mode
        self.connecting_path = connecting_path
        self.errors: dict[str, str] = {}
        self.experiment_run = _artifacts.experiment_run(
            client, repository, mode, run_id
        )
        self.archive = _artifacts.artifact(
            client, repository, self.experiment_run["id"]
        )
        self.names = set(self.archive.namelist())

    def read(self, path: str) -> bytes:
        return self.archive.read(path)

    def json(self, path: str):
        return json.loads(self.read(path))

    def attempt(self, name: str, compute, fallback):
        try:
            return compute()
        except Exception as error:  # 取れなかった欄は、その欄の行が成り立たない値にする
            self.errors[name] = f"{type(error).__name__}: {error}"
            return fallback

    def file_value(self, path: str) -> dict:
        """ファイルの記録の値。中身は、実験の出力か、データの用意の記録から取る。"""
        output = f"outputs/{path}"
        checksum = (
            _sha(self.read(output))
            if output in self.names
            else self.prepared_checksums.get(path)
        )
        return {"location": path, "checksum": checksum, "number": None, "fields": []}

    def file_text(self, path: str) -> str | None:
        output = f"outputs/{path}"
        return (
            self.read(output).decode(errors="replace") if output in self.names else None
        )

    def build(self) -> dict:
        """記録の組み立て（verify_experiment の工程は、準備 → 記録の組み立て → Lean 以外の検証＋ビルド → Lean の検証 → アップロード）。
        Lean に渡す記録のうち、artifact と、artifact の外の事実（GitHub の記録、宣言の commit）を集めたもの。
        Lean 以外の検証器の結果（CHECK_FIELDS）は入れない（entrypoints/verify_experiment.py の verify_without_lean が、この後に作る）。検証器が読む artifact の中身は、Builder に残す。"""
        repository, mode = self.repository, self.mode
        self.prepared = prepared = self.json(PREPARED_FILE)
        self.prepared_checksums = {
            entry["path"]: entry["checksum"] for entry in prepared if "path" in entry
        }
        trace = self.json(OBSERVED_OPERATIONS_FILE)
        events = trace["events"]
        self.raw_calls = trace["calls"] or []
        usage = self.json(USAGE_FILE)
        self.inference_server = server = (
            self.json(INFERENCE_SERVER_FILE)
            if INFERENCE_SERVER_FILE in self.names
            else None
        )
        calls = self.calls(trace)
        exchanges = self.exchanges(calls, prepared, server)
        metrics = json.loads(self.read(METRICS_FILE), parse_float=Fraction)
        run_id = self.experiment_run["id"]
        written = self.json(REPOSITORY_COMMIT_FILE)
        record = {
            "artifact": self.attempt(
                "artifact",
                lambda: _artifacts.artifact_digest(self.client, repository, run_id),
                {"digest": ""},
            ),
            "downloadedArtifactDigest": self.attempt(
                "downloadedArtifactDigest",
                lambda: _artifacts.downloaded_artifact_digest(
                    self.client, repository, run_id
                ),
                "?",
            ),
            "declaredCommit": declarations.declared_commit(),
            "verifiedCommit": written["commit"],
            "run": written["run"],
            "declarationChecksumAtExperimentRun": self.attempt(
                "declarationChecksumAtExperimentRun",
                lambda: self.declaration_checksum(True),
                "?",
            ),
            "declarationChecksumAtVerification": self.declaration_checksum(False),
            "environment": self.json(ENVIRONMENT_FILE),
            "parallelism": usage["configured"],
            "sampledUsage": usage["sampled"],
            "maxMemoryMebibytes": usage["final"]["maxMemoryMebibytes"],
            "remoteRun": self.remote_run(),
            "code": self.json(CODE_FILE),
            "datasetDownloads": [
                {key: entry[key] for key, _ in STRUCTURES["ObservedDatasetFile"]}
                for entry in prepared
            ],
            "modelDownloads": [
                {
                    "location": server["model"]["location"],
                    "checksum": server["model"]["checksum"],
                }
            ]
            if server
            else [],
            "calls": calls,
            "processes": trace["processes"],
            "folderOperations": self.folder_operations(events),
            "fileWriters": self.file_writers(events),
            "connections": sorted(
                {
                    (event["address"], event["port"])
                    for event in events
                    if event["operation"] == "connect"
                }
            ),
            "server": self.server(server, exchanges),
            "exchanges": exchanges,
            "outputs": [
                (key, [value] if isinstance(value, Fraction) else value)
                for key, value in metrics.items()
                if isinstance(value, Fraction)
                or (
                    isinstance(value, list)
                    and all(
                        isinstance(v, (Fraction, int)) and not isinstance(v, bool)
                        for v in value
                    )
                )
            ],
            "outputFlags": [
                (key, value)
                for key, value in metrics.items()
                if isinstance(value, list)
                and value
                and all(isinstance(v, bool) for v in value)
            ],
            "experimentRunCount": self.attempt(
                "experimentRunCount",
                lambda: len(_artifacts.experiment_runs(self.client, repository, mode)),
                0,
            ),
            "rows": sorted(
                {
                    value["sha256"]: value["rows"]
                    for original in trace["calls"] or []
                    for value in _arrays(
                        (original.get("arguments") or {})
                        | {"": original.get("returned")}
                    )
                }.items()
            ),
            "modelStructures": model_structures(trace["calls"] or []),
            "trialScores": [],
            "saveEpochs": [],
            "literatureDownloads": [
                {"source": entry["source"], "checksum": entry["checksum"]}
                for entry in self.json(LITERATURE_FILE)
            ]
            if LITERATURE_FILE in self.names
            else [],
            "literatureEntries": self.attempt(
                "literatureEntries", self.literature_entries, []
            ),
        }
        # 検証器が読むもの。検証器は GitHub を読まない
        self.code_sources = self.attempt("codeSources", self.read_code_sources, {})
        self.agent_log_branch = self.attempt(
            "agentLogBranch", self.read_agent_log_branch, None
        )
        return record

    def declaration_checksum(self, at_experiment_run_commit: bool) -> str:
        """宣言のチェックサム（Declarations.lean と TargetClaims.lean と、そこから import する、研究が書いた Lean のファイル）。実験の run が起動された commit（GitHub が run に記録したもの）のファイルか、検証するファイルのもの。"""
        paths = declarations.declaration_files()
        if not at_experiment_run_commit:
            # read_text は CRLF を LF に直すので、GitHub から取る中身と食い違う
            return _declaration_checksum([path.read_bytes().decode() for path in paths])
        owner, name = self.repository.split("/")
        commit = self.experiment_run["head_sha"]
        return _declaration_checksum(
            [
                self.client.get_repository_content(
                    owner, name, path.as_posix(), commit, "bytes"
                ).decode()
                for path in paths
            ]
        )

    def read_code_sources(self) -> dict[str, str | None]:
        """宣言した commit の、宣言した実装のファイルと、工程をつなぐファイルの中身（GitHub の記録）。忠実性の検証器と LLM as a judge が読む。
        commit に無いファイルは None。ほかの理由で取れなかったファイルは入れず、理由を errors に残す（読む検証器の値が取れないままになる）。"""
        commit = declarations.declared_commit()
        paths = {
            implementation["file"]
            for implementation in declared_specification.implementations().values()
        } | {self.connecting_path}
        owner, name = self.repository.split("/")
        sources: dict[str, str | None] = {}
        for path in sorted(paths):
            try:
                sources[path] = self.client.get_repository_content(
                    owner, name, path, commit, "bytes"
                ).decode()
            except Exception as error:
                if (
                    isinstance(error, GithubClientFatalError)
                    and error.status_code == 404
                ):
                    sources[path] = None
                else:
                    self.errors[f"codeSources.{path}"] = (
                        f"{type(error).__name__}: {error}"
                    )
        return sources

    def read_agent_log_branch(self) -> dict:
        """agent のログのブランチ（積み上がったログ、hook が commit の文に書いた値、途中から始めたログの始まり）と、
        そのブランチの操作の記録（GitHub）と、実験の run の起動の時刻。agent のログの検証器が読む。"""
        local_git.fetch_branch(Path("."), AGENT_LOG_BRANCH)
        logs, pushed, starts = read_branch(Path("."), f"origin/{AGENT_LOG_BRANCH}")
        owner, name = self.repository.split("/")
        return {
            "logs": logs,
            "pushed": pushed,
            "starts": starts,
            "activities": self.client.list_repository_activity(
                owner, name, AGENT_LOG_BRANCH
            ),
            "experimentRunStartedAt": self.experiment_run["created_at"],
        }

    def literature_entries(self) -> list[dict]:
        """宣言した記載ごとの、宣言した場所の文（取得した文献から読む）。宣言した意味は、文献の判定（llm_as_a_judge/literature.py）のために Builder に残す。"""
        entries: list[dict] = []
        # コードの記載は、意味を判定しない（None）
        self.literature_meanings: list[list[str] | None] = []
        for entry in literature.declared_entries():
            source, path, first, last = literature.parse_location(entry["location"])
            data = self.read(f"literature/{literature.literature_file_name(source)}")
            content = literature.entry_content(
                literature.archive_files(source, data), path, first, last
            )
            entries.append(
                {
                    "source": source,
                    "location": entry["location"],
                    "content": content,
                    "headers": [],
                }
            )
            self.literature_meanings.append(
                None if entry["isCode"] else entry["meaning"]
            )
        return entries

    def calls(self, trace: dict) -> list[dict]:
        events, observed = trace["events"], trace["calls"] or []
        nested: dict[int | None, list[range]] = {}
        # ライブラリの関数の中での読み書きは、それを呼んだ、実験コードの関数のものとする
        for call in observed:
            if not call["external"]:
                nested.setdefault(call.get("parent"), []).append(_event_range(call))
        result: list[dict] = []
        for index, call in enumerate(observed):
            name = call["function"]
            arguments = call.get("arguments") or {}
            # プロンプトのひな形の文は長く、Lean の中核での比較が重くなるので、SHA-256 にする
            prompt_template = {"template", "placeholder"} <= arguments.keys()
            settings = [
                (
                    key,
                    json.dumps(
                        _sha(value["value"].encode())
                        if prompt_template
                        and key == "template"
                        and value["type"] == "str"
                        else value["value"],
                        ensure_ascii=False,
                    ),
                )
                for key, value in arguments.items()
                if value and value.get("type") in SCALARS and "value" in value
            ]
            numeric = [
                (key, Fraction(repr(value["value"])))
                for key, value in arguments.items()
                if value and value.get("type") in ("int", "float") and "value" in value
            ]
            passed = [
                observed_value(item)
                for key, value in arguments.items()
                if not (value and value.get("type") in SCALARS and "value" in value)
                for item in _elements(value)
            ]
            own_events = [
                events[number]
                for number in _event_range(call)
                if (events[number]["writer"], events[number]["thread"])
                == (name, call["thread"])
            ]
            # Parquet などのライブラリは、自前のスレッド（実験コードの関数が動いていないスレッド）で読むことがある。
            # その読み込みは、外側の関数ではなく、そのとき実行中の一番内側の呼び出しのものとする
            library_events = [
                events[number]
                for number in _event_range(call)
                if not call["external"]
                and (events[number]["writer"], events[number]["process"])
                == (None, call["process"])
                and not any(number in inner for inner in nested.get(index, []))
            ]
            reads = sorted(
                {
                    event["path"]
                    for event in own_events + library_events
                    if _is_read(event)
                }
            )
            writes = sorted(
                {
                    event["path"]
                    for event in own_events
                    if event["operation"] in WRITE_OPERATIONS and event["path"]
                }
            )
            returned = (
                []
                if call.get("raised") or "returned" not in call
                else [observed_value(item) for item in _elements(call["returned"])]
            )
            result.append(
                {
                    "function": name,
                    "settings": settings,
                    "numericSettings": numeric,
                    "arguments": passed,
                    "returned": returned,
                    "raised": bool(call.get("raised")),
                    "reads": [self.file_value(path) for path in reads],
                    "writes": [self.file_value(path) for path in writes],
                    "seed": None,
                    "generator": None,
                    "process": call["process"],
                    "order": len(result),
                    "argumentsRead": call.get("arguments") is not None,
                }
            )
        made: dict[
            int, tuple[int, str]
        ] = {}  # 乱数生成器のアドレス → （作ったときのシード、型の名前）
        for call, original in zip(result, trace["calls"] or [], strict=False):
            arguments = original.get("arguments") or {}
            given = [
                item
                for value in arguments.values()
                for item in _elements(value)
                if item
                and item.get("type") in GENERATORS
                and item.get("address") in made
            ]
            if given:
                call["seed"], call["generator"] = made[given[0]["address"]]
            returned, seed = original.get("returned"), arguments.get("seed")
            if (
                returned
                and returned.get("type") in GENERATORS
                and seed
                and seed.get("type") == "int"
                and isinstance(seed.get("value"), int)
                and seed["value"] >= 0
            ):
                made[returned["address"]] = (seed["value"], returned["type"])
        return result

    def folder_operations(self, events: list[dict]) -> list[dict]:
        """フォルダごと（ファイルの上のフォルダ、すべての段）の、読み書きした関数と、ファイルの数。"""
        counted: dict[tuple[str, str, str], set[str]] = {}
        for event in events:
            path = event.get("path")
            if not path:
                continue
            if event["operation"] in WRITE_OPERATIONS:
                operation = "write"
            elif _is_read(event):
                operation = "read"
            else:
                continue
            parts = Path(path).parts
            for depth in range(1, len(parts)):
                counted.setdefault(
                    (operation, str(Path(*parts[:depth])), event["writer"] or "(不明)"),
                    set(),
                ).add(path)
        return [
            {
                "operation": operation,
                "folder": folder,
                "function": function,
                "fileCount": len(paths),
            }
            for (operation, folder, function), paths in sorted(counted.items())
        ]

    def file_writers(self, events: list[dict]) -> list[tuple[str, list[str]]]:
        writers: dict[str, set[str]] = {}
        for event in events:
            if event["operation"] in WRITE_OPERATIONS and event["path"]:
                writers.setdefault(event["path"], set()).add(
                    event["writer"] or "(不明)"
                )
        return [
            (path, sorted(functions)) for path, functions in sorted(writers.items())
        ]

    def remote_run(self) -> dict | None:
        if REMOTE_RUN_FILE not in self.names:
            return None
        remote = self.json(REMOTE_RUN_FILE)
        tree = self.attempt(
            "remoteRun.declaredCodeChecksum",
            lambda: local_git.tree_hash(Path("."), declarations.declared_commit()),
            "",
        )
        return {
            key: tree if key == "declaredCodeChecksum" else remote[key]
            for key, _ in STRUCTURES["RemoteRun"]
        }

    def server_log(self) -> str:
        return (
            self.read(INFERENCE_SERVER_LOG_FILE).decode(errors="replace")
            if INFERENCE_SERVER_LOG_FILE in self.names
            else ""
        )

    def exchanges(
        self, calls: list[dict], prepared: list[dict], server: dict | None
    ) -> list[dict]:
        if LLM_EXCHANGES_FILE not in self.names:
            return []
        config = _server_config() if server else {}
        vllm = config.get("kind") == "vllm"
        served = _vllm_requests(self.server_log()) if vllm else {}
        context_length = _context_length(server, config) if vllm else 0
        answer_lines = {
            line for entry in prepared for line in entry.get("testLineSha256s", [])
        }
        # 送った関数は、そのプロンプトを読み、そのレスポンスを書いた呼び出しの関数。会話をつなぐ関数が、後で同じプロンプトを読むことや、
        # 別の関数が同じ中身のプロンプトを送ることがあるので、プロンプトだけでは決めない。同じ組（同じプロンプトに空のレスポンスなど）が
        # 何度もあれば、呼び出しの順に 1 つずつ割り当てる。合う呼び出しが無ければ、プロンプトを最初に読んだ呼び出しの関数
        senders: dict[tuple[str, str], list[str]] = {}
        for call in calls:
            for read in call["reads"]:
                for written in call["writes"]:
                    if read["checksum"] and written["checksum"]:
                        senders.setdefault(
                            (read["checksum"], written["checksum"]), []
                        ).append(call["function"])
        readers: dict[str, str] = {}
        for call in calls:
            for value in call["reads"]:
                if value["checksum"]:
                    readers.setdefault(value["checksum"], call["function"])
        result = []
        for line in self.read(LLM_EXCHANGES_FILE).decode().splitlines():
            if not line:
                continue
            exchange = json.loads(line)
            request = (
                exchange["request"] if isinstance(exchange["request"], dict) else {}
            )
            messages = request.get("messages") or []
            prompt = (
                messages[0].get("content", "")
                if len(messages) == 1 and isinstance(messages[0], dict)
                else json.dumps(messages)
            )
            response = (
                exchange["response"] if isinstance(exchange["response"], dict) else {}
            )
            succeeded = exchange["status"] == 200
            settings = (
                response.get("__verbose", {}).get("generation_settings", {})
                if succeeded
                else {}
            )
            sampling = [
                json.dumps(settings[field], ensure_ascii=False)
                for field in SAMPLING_FIELDS
                if field in settings
            ]
            seed, verbose_prompt = (
                settings.get("seed"),
                response.get("__verbose", {}).get("prompt") if succeeded else None,
            )
            truncated = bool(response.get("__verbose", {}).get("truncated", False))
            if vllm:
                request_log = served.get(response.get("id"), {}) if succeeded else {}
                sampling, seed, verbose_prompt = (
                    request_log.get("sampling", []),
                    request_log.get("seed"),
                    request_log.get("prompt"),
                )
                usage = response.get("usage") or {}
                truncated = (usage.get("prompt_tokens") or 0) + (
                    usage.get("completion_tokens") or 0
                ) >= context_length
            content = _content(response) if succeeded else ""
            prompt_checksum, response_checksum = (
                _sha(prompt.encode()),
                _sha(content.encode()) if succeeded else EMPTY,
            )
            result.append(
                {
                    "function": matching.pop(0)
                    if (matching := senders.get((prompt_checksum, response_checksum)))
                    else readers.get(prompt_checksum, "(不明)"),
                    "upstream": exchange.get("url", ""),
                    "settings": sorted(
                        (key, json.dumps(value, ensure_ascii=False))
                        for key, value in request.items()
                        if key != "messages"
                    ),
                    "prompt": prompt_checksum,
                    "status": exchange["status"],
                    "response": response_checksum,
                    "model": response.get("model", ""),
                    "sampling": sampling,
                    "seed": seed
                    if isinstance(seed, int)
                    and not isinstance(seed, bool)
                    and seed >= 0
                    else None,
                    "serverVersion": response.get("system_fingerprint"),
                    "truncated": truncated,
                    "cachedTokenCount": int(
                        (
                            (response.get("usage") or {}).get("prompt_tokens_details")
                            or {}
                        ).get("cached_tokens", 0)
                        or 0
                    ),
                    "answerLineCount": sum(
                        _sha(text.strip().encode()) in answer_lines
                        for text in prompt.splitlines()
                    ),
                    "_promptText": prompt,
                    "_verbosePrompt": verbose_prompt,
                    "_messages": messages,
                }
            )
        return result

    def server(self, server: dict | None, exchanges: list[dict]) -> dict:
        if server is None:
            return {
                "address": "",
                "archive": {"location": "", "checksum": ""},
                "command": [],
                "parallelism": ZERO_PARALLELISM,
                "sampledUsage": ZERO_USAGE,
                "maxMemoryMebibytes": 0,
                "contextLength": 0,
                "concurrentRequestCount": 0,
                "loadedModelChecksum": "",
                "processedRequestCount": 0,
                "chatTemplateCheck": {
                    "templateChecksum": "",
                    "thinking": False,
                    "responseCount": 0,
                    "mismatchedPromptCount": 0,
                },
            }
        config = _server_config()
        props = server["queries"].get("props", {})
        if "archive" in server:
            archive = server["archive"]
        else:  # 取得元の git のタグから組んだ推論サーバーは、取得元とタグを場所、commit をチェックサムとする
            source = server["source"]
            archive = {
                "location": f"{source['repository']}@{source['tag']}",
                "checksum": source["commit"],
            }
        # 処理したリクエストの数は、processed_pattern（無ければ log_pattern）に合う行の数
        pattern = config.get("processed_pattern", config["log_pattern"])
        log = self.server_log()
        template = server.get("chatTemplate", props.get("chat_template", ""))
        succeeded = [exchange for exchange in exchanges if exchange["status"] == 200]
        sampled = server["usage"]["sampled"]
        return {
            "address": server.get("address", ""),
            "archive": archive,
            "command": server["command"],
            "parallelism": server["usage"]["configured"],
            "sampledUsage": {
                key: sampled[key] for key, _ in STRUCTURES["SampledUsage"]
            },
            "maxMemoryMebibytes": server["usage"]["final"]["maxMemoryMebibytes"],
            "contextLength": _context_length(server, config),
            "concurrentRequestCount": _concurrency(server, config, log),
            "loadedModelChecksum": server["loadedModel"]["checksum"],
            "processedRequestCount": sum(
                bool(re.search(pattern, line)) for line in log.splitlines()
            ),
            # 合わないプロンプトの数は計算した値（derived_values.chat_template_mismatches）が数え、entrypoints/verify_experiment.py の merged で上書きする。上書きされなければ、すべて合わない
            "chatTemplateCheck": {
                "templateChecksum": _sha(template.encode()),
                "thinking": True,
                "responseCount": len(succeeded),
                "mismatchedPromptCount": len(succeeded),
            },
        }


MEMORY = "memory"
SAMPLING_FIELDS = (
    "temperature",
    "top_k",
    "top_p",
    "min_p",
    "repeat_penalty",
    "samplers",
)
# vLLM がログの SamplingParams に書く、サンプリングの設定値（この順に並べる）
VLLM_SAMPLING_FIELDS = (
    "temperature",
    "top_k",
    "top_p",
    "min_p",
    "repetition_penalty",
    "presence_penalty",
    "frequency_penalty",
)


def _server_config() -> dict:
    return execution_config().get("inference_server") or {}


def _context_length(server: dict, config: dict) -> int:
    """推論サーバーのコンテキスト長。llama.cpp は問い合わせ props の n_ctx、vLLM は問い合わせ models の max_model_len。"""
    if config.get("kind") == "vllm":
        return server["queries"]["models"]["data"][0]["max_model_len"]
    return (
        server["queries"]
        .get("props", {})
        .get("default_generation_settings", {})
        .get("n_ctx", 0)
    )


def _concurrency(server: dict, config: dict, log: str) -> int:
    """リクエストの同時処理数。llama.cpp は問い合わせ props の total_slots。vLLM は問い合わせで答えないので、起動のログの max_num_seqs（既定のままなら 0）。"""
    if config.get("kind") == "vllm":
        match = re.search(r"non-default args: .*'max_num_seqs': (\d+)", log)
        return int(match.group(1)) if match else 0
    return server["queries"].get("props", {}).get("total_slots", 0)


def _vllm_requests(log: str) -> dict[str, dict]:
    """vLLM のログ（--enable-log-requests と --log-level DEBUG）の、リクエストの id ごとの、サンプリングの設定値、シード、テンプレートを当てた後のプロンプト。"""
    requests: dict[str, dict] = {}
    for line in log.splitlines():
        if match := re.search(
            r"Received request ([^\s:]+): params: SamplingParams\((.*)\), lora_request",
            line,
        ):
            values = {
                name: ast.literal_eval(value)
                for name, value in re.findall(
                    r"(?<![\w.])(\w+)=([-+\w.]+)(?=, |$)", match.group(2)
                )
            }
            requests.setdefault(match.group(1), {}).update(
                sampling=[
                    json.dumps(values[field])
                    for field in VLLM_SAMPLING_FIELDS
                    if field in values
                ],
                seed=values.get("seed"),
            )
        elif match := re.search(
            r"Request (\S+) details: prompt: (.*), prompt_token_ids: ", line
        ):
            requests.setdefault(match.group(1), {})["prompt"] = ast.literal_eval(
                match.group(2)
            )
    return requests


def _chat_template_environment() -> jinja2.sandbox.ImmutableSandboxedEnvironment:
    """chat template を当てる環境。transformers の apply_chat_template と同じ設定（tojson の引数、raise_exception、loopcontrols）。"""
    environment = jinja2.sandbox.ImmutableSandboxedEnvironment(
        trim_blocks=True, lstrip_blocks=True, extensions=["jinja2.ext.loopcontrols"]
    )
    environment.filters["tojson"] = (
        lambda value,
        ensure_ascii=False,
        indent=None,
        separators=None,
        sort_keys=False: json.dumps(
            value,
            ensure_ascii=ensure_ascii,
            indent=indent,
            separators=separators,
            sort_keys=sort_keys,
        )
    )

    def raise_exception(message):
        raise jinja2.TemplateError(message)

    environment.globals["raise_exception"] = raise_exception
    return environment


ZERO_PARALLELISM = {"threadCount": 0, "processCount": 0, "gpuCount": 0}
ZERO_USAGE = {
    "peakMemoryMebibytes": 0,
    "peakThreadCount": 0,
    "peakProcessCount": 0,
    "peakGpuProcessCount": 0,
}


def read_branch(
    repository_directory: Path, reference: str
) -> tuple[dict[str, list[bytes]], list[dict], dict[str, dict]]:
    """ログのブランチから、積み上がったログ（名前 → 行）と、commit の文の値（古い順）と、途中から始めたログの始まり（名前 → 行数とハッシュチェーンの値）を読む。"""
    pushed = [
        json.loads(line)
        for line in local_git.commit_subjects(repository_directory, reference)
    ]
    logs: dict[str, list[bytes]] = {}
    starts: dict[str, dict] = {}
    with tarfile.open(
        fileobj=io.BytesIO(local_git.archive(repository_directory, reference))
    ) as archive:
        # ファイルの名前は、最初の行の番号（桁をそろえてある）で始まるので、名前の順が、行の順
        for member in sorted(archive.getmembers(), key=lambda member: member.name):
            if (
                member.isfile()
                and member.name.startswith(LOGS + "/")
                and member.name.endswith("/start.json")
            ):
                starts[Path(member.name).parent.name] = json.loads(
                    archive.extractfile(member).read()
                )
            elif member.isfile() and member.name.startswith(LOGS + "/"):
                logs.setdefault(Path(member.name).parent.name, []).extend(
                    line + b"\n"
                    for line in archive.extractfile(member).read().split(b"\n")[:-1]
                )
    return logs, pushed, starts


def _without_private(value):
    if isinstance(value, dict):
        return {
            key: _without_private(item)
            for key, item in value.items()
            if not key.startswith("_")
        }
    if isinstance(value, (list, tuple)):
        return [_without_private(item) for item in value]
    return value


def write(record: dict, errors: dict[str, str]) -> None:
    """記録の全体（entrypoints/verify_experiment.py の merged の形）を values.json に、取れなかった値の理由を values_errors.json に書く。
    Lean の検証は、values.json を、Lean が読むファイルに書き直して読む（record_files_for_lean.py）。有理数は Fraction の文字列（"分子/分母"）になる。"""
    VALUES.write_text(
        json.dumps(_without_private(record), ensure_ascii=False, indent=1, default=str)
        + "\n",
        encoding="utf-8",
    )
    VALUES_ERRORS.write_text(
        json.dumps(errors, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
