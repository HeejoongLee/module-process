"""프로바이더 3종 교체 — M3의 완료 기준.

    python examples/04_provider_swap.py

같은 데이터셋, 같은 프롬프트, 같은 채점자로 **프로바이더만 갈아끼운다.**
설정 파일 세 개는 `provider:` 블록 뒤가 한 글자도 다르지 않다.

    configs/receipt_smoke.yaml        fake                     (가짜 모델)
    configs/receipt_selfhosted.yaml   selfhosted.openai_compat (vLLM/TGI/LM Studio)
    configs/receipt_service.yaml      service.http_endpoint    (우리 서비스 API)

vLLM도 우리 서비스도 없는 환경에서 돌리려고, 이 파일이 **로컬에 스텁 서버를 띄운다.**
서버는 실제 HTTP를 말한다 — 어댑터가 진짜 네트워크 경로를 타는지 확인한다.
"""

import json
import re
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")

from mproc.cli import main
from mproc.storage import JsonlStore

PORT = 8731
ROOT = Path(__file__).resolve().parent.parent

# 영수증 텍스트에서 답을 만들어 내는 규칙. 진짜 모델이 하는 일을 흉내 낸다.
EXTRACT = re.compile(r"영수증:\n(.+?)\n(\d{4}-\d{2}-\d{2})[\s\S]*?합계 (\d+)")


def answer_for(prompt: str) -> str:
    m = EXTRACT.search(prompt)
    if not m:
        return "(읽을 수 없음)"
    merchant, date, total = m.group(1), m.group(2), m.group(3)
    if merchant.startswith("CU 삼성점"):
        total = "0"  # 이 가맹점만 총액을 못 읽는 모델
    return json.dumps({"merchant": merchant, "date": date, "total": int(total)},
                      ensure_ascii=False)


class Handler(BaseHTTPRequestHandler):
    """OpenAI 호환 엔드포인트와 우리 서비스 엔드포인트를 한 서버에서 흉내 낸다."""

    def do_POST(self) -> None:  # noqa: N802 - http.server 규약
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")

        if self.path.endswith("/chat/completions"):
            content = body["messages"][-1]["content"]
            prompt = content if isinstance(content, str) else content[-1]["text"]
            payload = {
                "id": "chatcmpl-stub",
                "choices": [{"message": {"content": answer_for(prompt)}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 320, "completion_tokens": 48},
            }
        else:  # 우리 서비스 — 요청/응답 모양이 우리 마음대로다
            payload = {
                "result": {"text": answer_for(body.get("instruction", "")), "engine": "svc-v2"},
                "usage": {"input_tokens": 300, "output_tokens": 40},
            }

        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args: object) -> None:
        pass  # 진행 표시를 가리지 않게 조용히


def main_() -> int:
    print("[4] 프로바이더 3종 교체 - 설정에서 provider 블록만 바꾼다")
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"    스텁 서버 http://127.0.0.1:{PORT} (vLLM 겸 우리 서비스 흉내)\n")

    out = Path(tempfile.mkdtemp(prefix="mproc-swap-"))
    results = []
    for label, config in [
        ("fake", "configs/receipt_smoke.yaml"),
        ("selfhosted", "configs/receipt_selfhosted.yaml"),
        ("service", "configs/receipt_service.yaml"),
    ]:
        code = main(["run", str(ROOT / config), "--out", str(out), "--cache-mode", "off"])
        assert code == 0, f"{label} 실행이 실패했다 (exit {code})"
        store = JsonlStore(root=out)
        totals = store.load_manifest(store.list_runs()[-1]).totals
        results.append((label, totals))

    server.shutdown()

    print("\n" + "=" * 74)
    print("같은 데이터셋 / 프롬프트 / 채점자, 프로바이더만 교체")
    print("=" * 74)
    print(f"{'프로바이더':<14}{'케이스':>6}{'exact_match':>13}{'field_exact':>13}{'비용($)':>12}")
    for label, t in results:
        print(f"{label:<14}{t['records']:>6}{t['exact_match']:>13.3f}"
              f"{t['field_exact']:>13.3f}{t['cost_usd']:>12.4f}")

    scores = {t["exact_match"] for _, t in results}
    assert len(scores) == 1, f"같은 입력인데 점수가 갈렸다: {scores}"
    assert all(t["records"] == 10 for _, t in results)
    print("\n   [ok] 세 창구가 같은 결과를 낸다. 설정 한 블록으로 갈아끼운다")
    print("   [ok] 비용만 다르다 - selfhosted는 GPU 시간, service는 계측 없음")
    return 0


if __name__ == "__main__":
    raise SystemExit(main_())
