"""CLI — 설정 파일 한 장에서 실행까지.

여기가 유일하게 전체를 조립하는 자리다. 조립이 실제로 되는지만 본다.
"""

import json

import pytest
from mproc.cli import main
from mproc.storage import JsonlStore

CONFIG = """
run:
  name: smoke
  seed: 42
  concurrency: 2
  cache_dir: null
  output_dir: {out}
dataset:
  type: jsonl
  path: {data}
  version: v4
provider:
  type: fake
  cost_per_call: 0.001
  script:
    '합계 (\\d+)': '{{"total": \\1}}'
prompt:
  text: "영수증:\\n{{{{ receipt }}}}\\n총액을 JSON으로 답하세요."
  version: receipt/v1
params:
  max_tokens: 256
parser:
  type: json
scorers:
  - exact_match
  - parse_ok
"""


@pytest.fixture
def workspace(tmp_path):
    data = tmp_path / "golden.jsonl"
    data.write_text(
        "\n".join(
            json.dumps(
                {
                    "id": f"c{i}",
                    "inputs": {"receipt": f"GS25\n합계 {1000 * i}"},
                    "expected": {"total": 1000 * i},
                },
                ensure_ascii=False,
            )
            for i in range(1, 6)
        )
        + "\n",
        encoding="utf-8",
    )
    cfg = tmp_path / "c.yaml"
    cfg.write_text(
        CONFIG.format(out=(tmp_path / "runs").as_posix(), data=data.as_posix()),
        encoding="utf-8",
    )
    return cfg, tmp_path


def test_설정_한_장으로_실행된다(workspace, capsys):
    cfg, tmp_path = workspace
    assert main(["run", str(cfg)]) == 0

    out = capsys.readouterr().out
    assert "golden v4" in out or "v4" in out
    assert "exact_match" in out

    store = JsonlStore(root=tmp_path / "runs")
    runs = store.list_runs()
    assert len(runs) == 1
    records = list(store.load_records(runs[0]))
    assert len(records) == 5
    assert store.load_manifest(runs[0]).totals["exact_match"] == 1.0


def test_dry_run은_모델을_부르지_않는다(workspace, capsys):
    cfg, tmp_path = workspace
    assert main(["run", str(cfg), "--dry-run"]) == 0
    assert "dry-run" in capsys.readouterr().out
    assert not (tmp_path / "runs").exists()


def test_limit으로_일부만(workspace, capsys):
    cfg, tmp_path = workspace
    assert main(["run", str(cfg), "--limit", "2"]) == 0
    store = JsonlStore(root=tmp_path / "runs")
    assert len(list(store.load_records(store.list_runs()[0]))) == 2


def test_예산을_넘기면_1을_돌려준다(workspace):
    """CI가 종료 코드로 판단할 수 있어야 한다."""
    cfg, _ = workspace
    assert main(["run", str(cfg), "--max-cost", "0.002", "--concurrency", "1"]) == 1


def test_실행_목록(workspace, capsys):
    cfg, tmp_path = workspace
    main(["run", str(cfg)])
    capsys.readouterr()

    assert main(["runs", "--out", str(tmp_path / "runs")]) == 0
    out = capsys.readouterr().out
    assert "smoke" in out
    assert "exact_match=1.0" in out


def test_기록이_없으면_조용히_말한다(tmp_path, capsys):
    assert main(["runs", "--out", str(tmp_path / "없음")]) == 0
    assert "실행 기록이 없다" in capsys.readouterr().out
