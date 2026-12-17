"""SciGym の研究のために足した部品の確かめ。中継、表のデータの用意、照合の問い合わせ、文献の照合、利用者の発言の URL。

本物の LLM の API と、本物のデータは使わない（中継の上流は、手元に立てた作り物）。"""

import hashlib
import json
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from airas.verifiers.agent_log import agent_log
from airas.verifiers.experiment_workflow import llm_proxy, run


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
    monkeypatch.chdir(tmp_path)
    dataset = {
        "name": "sbml",
        "kind": "parquet",
        "path": "data/small.parquet",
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
        "sanity": {"generator": "sbml", "extra_species_counts": [0, 40]},
    }
    prepared = run._prepare_dataset(dataset, "sanity")
    assert sorted(path.name for path in Path("data/inputs/SANITY0000").iterdir()) == [
        "partial.xml"
    ]
    assert sorted(path.name for path in Path("data/answers/SANITY0001").iterdir()) == [
        "partial.xml",
        "truth.sedml",
        "truth.xml",
    ]
    assert [
        Path(f"data/inputs/SANITY000{n}/partial.xml").read_text().count("<species ")
        for n in (0, 1)
    ] == [3, 43]
    assert [field["name"] for field in prepared["fields"]] == [
        "folder_name",
        "truth_xml",
        "partial",
        "truth_sedml",
    ]
    assert {field["count"] for field in prepared["fields"]} == {2}
    # 正解だけにある行（反応の行）は記録し、入力にもある行（種の行）は記録しない
    truth = Path("data/answers/SANITY0000/truth.xml").read_text().splitlines()

    def digest(line):
        return hashlib.sha256(line.strip().encode()).hexdigest()

    assert (
        digest(next(line for line in truth if "<reaction " in line))
        in prepared["testLineSha256s"]
    )
    assert (
        digest(next(line for line in truth if "<listOfSpecies>" in line))
        not in prepared["testLineSha256s"]
    )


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
                    "content": [{"type": "text", "text": "and arxiv.org/pdf/1234.5678"}]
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
    assert agent_log.user_arxiv_ids(lines) == ["arXiv:1234.5678", "arXiv:2507.02083v2"]


def test_text_lines_of_the_answers_are_found_in_tool_results():
    line = '<reaction id="r0" reversible="false" fast="false">'
    calls = [
        {"id": "t1", "name": "Bash", "result": f"  {line}  \nother"},
        {"id": "t2", "name": "Bash", "result": "nothing"},
    ]
    assert agent_log.content_hits(
        calls, set(), {hashlib.sha256(line.encode()).hexdigest()}
    ) == [{"toolUseId": "t1", "tool": "Bash"}]
