"""SciGym の研究のために足した部品の確かめ。中継、表のデータの用意（本番）、照合の問い合わせ、文献の照合、利用者の発言の URL。

本物の LLM の API と、本物のデータは使わない（中継の上流は、手元に立てた作り物）。"""

import hashlib
import json
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from airas.verification.observation_and_record.observers import llm_proxy
from airas.verification.observation_and_record.targets import datasets
from airas.verification.verifiers.agent_log import agent_log


def test_the_proxy_adds_the_key_and_records_without_it(tmp_path):
    seen = {}

    class Upstream(BaseHTTPRequestHandler):
        def do_POST(self):
            seen["authorization"] = self.headers["Authorization"]
            seen["path"] = self.path
            body = json.dumps(
                {"model": "glm", "choices": [{"message": {"content": "answer"}}]}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *arguments):
            pass

    upstream = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    threading.Thread(target=upstream.serve_forever, daemon=True).start()
    proxy = llm_proxy.serve(
        f"http://127.0.0.1:{upstream.server_port}/v1",
        "secret-key",
        0,
        tmp_path / "log.jsonl",
    )
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{proxy.server_port}/v1/chat/completions",
        method="POST",
        data=json.dumps(
            {"model": "glm", "messages": [{"role": "user", "content": "question"}]}
        ).encode(),
    )
    assert (
        json.loads(urllib.request.urlopen(request).read())["choices"][0]["message"][
            "content"
        ]
        == "answer"
    )
    assert seen == {
        "authorization": "Bearer secret-key",
        "path": "/v1/chat/completions",
    }
    recorded = (tmp_path / "log.jsonl").read_text()
    assert "secret-key" not in recorded
    entry = json.loads(recorded)
    assert (
        entry["status"] == 200
        and entry["request"]["messages"][0]["content"] == "question"
    )
    assert (
        entry["url"] == f"http://127.0.0.1:{upstream.server_port}/v1/chat/completions"
    )


def test_a_parquet_is_split_into_inputs_and_answers(tmp_path, monkeypatch):
    import pyarrow as arrow
    import pyarrow.parquet as parquet
    import pytest

    monkeypatch.chdir(tmp_path)
    reaction = '<reaction id="r1" reversible="false" fast="false">'
    species = '<species id="s1" compartment="c" initialAmount="1"/>'
    source = tmp_path / "source.parquet"
    parquet.write_table(
        arrow.Table.from_pylist(
            [
                {
                    "folder_name": name,
                    "partial": f"<listOfSpecies>\n{species}\n",
                    "truth_xml": f"<listOfSpecies>\n{species}\n{reaction}\n",
                    "truth_sedml": "<sedML/>",
                }
                for name in ("A", "B")
            ]
        ),
        source,
    )
    dataset = {
        "name": "sbml",
        "kind": "parquet",
        "path": "data/small.parquet",
        "location": source.as_uri(),
        "instance_column": "folder_name",
        "files": [
            {
                "column": "partial",
                "name": "partial.xml",
                "places": ["data/inputs", "data/answers"],
            },
            {
                "column": "truth_xml",
                "name": "truth.xml",
                "places": ["data/answers"],
                "test": True,
            },
            {
                "column": "truth_sedml",
                "name": "truth.sedml",
                "places": ["data/answers"],
                "test": True,
            },
        ],
    }
    # 合成の表が書かれていなければ、試運転を本番のデータに切り替えずに止める
    with pytest.raises(KeyError, match="sanity"):
        datasets.prepare_dataset(dataset, "sanity")
    prepared = datasets.prepare_dataset(dataset, "full")
    assert sorted(path.name for path in Path("data/inputs/A").iterdir()) == [
        "partial.xml"
    ]
    assert sorted(path.name for path in Path("data/answers/B").iterdir()) == [
        "partial.xml",
        "truth.sedml",
        "truth.xml",
    ]
    assert {field["count"] for field in prepared["fields"]} == {2}

    def digest(line):
        return hashlib.sha256(line.encode()).hexdigest()

    # 正解だけにある行（反応の行）は記録し、入力にもある行（種の行）は記録しない
    assert digest(reaction) in prepared["testLineSha256s"]
    assert digest(species) not in prepared["testLineSha256s"]


def test_a_sanity_run_uses_the_synthetic_table_of_the_repository(tmp_path, monkeypatch):
    import pyarrow as arrow
    import pyarrow.parquet as parquet

    monkeypatch.chdir(tmp_path)
    Path("src/sanity").mkdir(parents=True)
    parquet.write_table(
        arrow.Table.from_pylist([{"id": "synthetic", "question": "q"}]),
        "src/sanity/table.parquet",
    )
    prepared = datasets.prepare_dataset(
        {
            "name": "table",
            "kind": "parquet",
            "path": "data/table.parquet",
            # 本番の取得元を読みに行けば、ここで失敗する
            "location": (tmp_path / "missing.parquet").as_uri(),
            "instance_column": "id",
            "files": [
                {"column": "question", "name": "question.txt", "places": ["data/in"]}
            ],
            "sanity": {"file": "src/sanity/table.parquet"},
        },
        "sanity",
    )
    assert Path("data/in/synthetic/question.txt").read_text() == "q"
    assert prepared["location"] == "sanity:table"


def test_only_the_user_messages_give_arxiv_ids():
    lines = [
        json.dumps(entry).encode() + b"\n"
        for entry in [
            {
                "type": "user",
                "message": {
                    "content": "この論文です https://arxiv.org/abs/2507.02083v2"
                },
            },
            {
                "type": "user",
                "message": {
                    "content": [
                        {
                            "type": "text",
                            "text": "and arxiv.org/pdf/1234.5678 "
                            f"https://github.com/a/b/blob/{'c' * 40}/Ste.lean "
                            "https://github.com/a/b",
                        }
                    ]
                },
            },
            {
                "type": "user",
                "message": {
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": "t",
                            "content": "https://arxiv.org/abs/9999.99999v1",
                        }
                    ]
                },
            },
            {
                "type": "assistant",
                "message": {
                    "content": [
                        {"type": "text", "text": "https://arxiv.org/abs/1111.11111v3"}
                    ]
                },
            },
        ]
    ]
    assert agent_log.user_sources(lines) == [
        "arXiv:1234.5678",
        "arXiv:2507.02083v2",
        f"github:a/b@{'c' * 40}",
    ]


def test_text_lines_of_the_answers_seen_in_tool_results():
    line = '<reaction id="r0" reversible="false" fast="false">'
    calls = [
        {"id": "t1", "name": "Bash", "result": f"  {line}  \nother"},
        {"id": "t2", "name": "Bash", "result": "nothing"},
    ]
    seen, unseen = (hashlib.sha256(text.encode()).hexdigest() for text in (line, "x"))
    assert agent_log.viewed_rows(calls, set(), {seen, unseen}) == {seen}
