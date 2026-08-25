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
    assert "exact_match" in out and "1.0000" in out


def test_기록이_없으면_조용히_말한다(tmp_path, capsys):
    assert main(["runs", "--out", str(tmp_path / "없음")]) == 0
    assert "실행 기록이 없다" in capsys.readouterr().out


# --------------------------------------------------------------------- 게이트 (M5)

GATE = """
gate:
  threshold:
    exact_match: {min: %s}
"""


def _with_gate(cfg, minimum="0.9"):
    cfg.write_text(cfg.read_text(encoding="utf-8") + GATE % minimum, encoding="utf-8")
    return cfg


def test_실행_하나로_빨강_초록이_난다(workspace, capsys):
    """CI는 명령 하나로 판정까지 끝나야 한다."""
    cfg, _ = workspace
    assert main(["run", str(_with_gate(cfg, "0.9"))]) == 0
    assert "배포를 막지 않는다" in capsys.readouterr().out


def test_임계값을_못_넘으면_1(workspace, capsys):
    cfg, _ = workspace
    assert main(["run", str(_with_gate(cfg, "1.5"))]) == 1
    assert "막혔다" in capsys.readouterr().out


def test_모델을_다시_부르지_않고_판정만_다시_한다(workspace, capsys):
    """임계값을 고칠 때마다 돈을 쓰면 아무도 임계값을 조정하지 않는다."""
    cfg, tmp_path = workspace
    main(["run", str(cfg)])
    capsys.readouterr()

    assert main(["gate", str(_with_gate(cfg, "0.9"))]) == 0
    _with_gate(cfg, "1.5")  # 같은 파일에 더 엄한 기준을 덧붙인다
    assert main(["gate", str(cfg)]) == 1


def test_승격하고_비교한다(workspace, capsys):
    cfg, tmp_path = workspace
    runs_dir = str(tmp_path / "runs")
    main(["run", str(cfg)])
    capsys.readouterr()

    assert main(["baseline", "promote", "--name", "prod", "--out", runs_dir]) == 0
    assert "prod" in capsys.readouterr().out

    assert main(["baseline", "list", "--out", runs_dir]) == 0
    assert "prod" in capsys.readouterr().out

    main(["run", str(cfg)])
    capsys.readouterr()
    store = JsonlStore(root=runs_dir)
    assert main(["compare", "prod", store.list_runs()[-1], "--out", runs_dir]) == 0
    assert "의미 있는 변화 없음" in capsys.readouterr().out


def test_골든셋이_바뀌면_2를_돌려준다(workspace, capsys):
    """품질이 나빠진 것과 비교할 수 없는 것은 사람이 할 일이 다르다."""
    cfg, tmp_path = workspace
    runs_dir = str(tmp_path / "runs")
    main(["run", str(cfg)])
    main(["baseline", "promote", "--name", "prod", "--out", runs_dir])
    capsys.readouterr()

    cfg.write_text(cfg.read_text(encoding="utf-8").replace("version: v4", "version: v5"),
                   encoding="utf-8")
    _with_gate(cfg, "0.9")
    cfg.write_text(cfg.read_text(encoding="utf-8") + "  baseline: prod\n", encoding="utf-8")

    assert main(["run", str(cfg)]) == 2
    assert "비교 불가" in capsys.readouterr().out


def test_리포트는_한_장의_HTML이다(workspace, capsys):
    cfg, tmp_path = workspace
    main(["run", str(cfg)])
    capsys.readouterr()

    assert main(["report", "--out", str(tmp_path / "runs")]) == 0
    store = JsonlStore(root=tmp_path / "runs")
    html = (store.run_dir(store.list_runs()[0]) / "report.html").read_text(encoding="utf-8")
    assert "<!doctype html>" in html
    assert "http" not in html, "바깥을 부르지 않는다"
