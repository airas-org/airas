"""LLM の API との通信の中継。実験のプロセスの外で動き、鍵を足して上流に送り、リクエストとレスポンスを記録する。

実験のプロセスには、鍵を渡さない。なので、実験は、中継を通さずに LLM の API を呼べない。
記録は 1 行に 1 つの JSON（時刻、パス、送り先の URL、リクエストの本文、HTTP の状態、レスポンスの本文）。鍵は、記録に入らない（上流に送るときに足すだけ）。

使い方: python -m airas.verifiers.experiment_workflow.llm_proxy --upstream <URL> [--key-variable <環境変数の名前>] --port <番号> --output <記録>
--key-variable を省くと、鍵を足さずに送る（上流が、鍵の要らない、自前の推論サーバーのとき）。
"""

import argparse
import json
import os
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# 上流の応答を待つ時間（秒）。大きなプロンプトでは、数分かかる
TIMEOUT = 1800


def _parsed(body: bytes):
    try:
        return json.loads(body)
    except ValueError:
        return body.decode(errors="replace")


def serve(
    upstream: str, key: str | None, port: int, output: Path
) -> ThreadingHTTPServer:
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            url = upstream.rstrip("/") + self.path.removeprefix("/v1")
            # 鍵が無い上流（自前の推論サーバー）には、鍵を足さない
            request = urllib.request.Request(
                url,
                data=body,
                method="POST",
                headers={"Content-Type": "application/json"}
                | ({"Authorization": f"Bearer {key}"} if key else {}),
            )
            try:
                with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                    status, returned = response.status, response.read()
            except urllib.error.HTTPError as error:
                status, returned = error.code, error.read()
            except (
                OSError
            ) as error:  # 上流に届かなかった。実験には 502 を返し、理由を記録する
                status, returned = 502, json.dumps({"error": str(error)}).encode()
            with lock, output.open("a", encoding="utf-8") as log:
                log.write(
                    json.dumps(
                        {
                            "time": datetime.now(timezone.utc).isoformat(
                                timespec="seconds"
                            ),
                            "path": self.path,
                            "url": url,
                            "request": _parsed(body),
                            "status": status,
                            "response": _parsed(returned),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(returned)))
            self.end_headers()
            self.wfile.write(returned)

        def log_message(self, *arguments):
            pass

    output.touch()
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--upstream", required=True)
    parser.add_argument("--key-variable")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    key = os.environ[arguments.key_variable] if arguments.key_variable else None
    serve(arguments.upstream, key, arguments.port, arguments.output).serve_forever()
