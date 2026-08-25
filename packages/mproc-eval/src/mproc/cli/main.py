"""명령줄 표면.

    mproc run <config>                    단일 실행 (gate가 설정에 있으면 판정까지)
    mproc run <config> --resume <id>      중단된 실행 이어하기
    mproc runs                            지난 실행 목록 (리더보드)
    mproc gate <config> --run <id>        판정만 다시 -> exit code
    mproc compare <id-a> <id-b>           두 실행의 차이
    mproc report <id> [--baseline 이름]   HTML 한 장
    mproc baseline promote <id> --name X  이 실행을 기준으로 삼는다

exit code: **0** 통과 · **1** 위반 또는 중단 · **2** 비교 불가.

`replay` · `sweep`은 M6에서 붙는다.

**여기가 유일하게 전체를 import 하는 자리다**(허용된 예외). 조립은 맨 위에서만 한다.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import subprocess
import sys
from pathlib import Path
from typing import Any

from mproc.config import load_config
from mproc.core import GateResult, GenParams, RunManifest
from mproc.datasets import sample as sample_dataset
from mproc.experiments import build_summary, run_pipeline
from mproc.gates import build_gate
from mproc.observability import Progress
from mproc.registry import (
    build_dataset_source,
    build_media_store,
    build_parser,
    build_provider,
    build_renderer,
    build_scorers,
)
from mproc.reporting import diff_runs, format_diff, leaderboard, render_report
from mproc.storage import BaselineStore, JsonlStore, new_run_id, utcnow

__all__ = ["main"]

log = logging.getLogger("mproc.cli")


def _code_version() -> str:
    """어떤 코드로 돌린 결과인지. 3주 뒤에 답할 수 있어야 한다."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return "unknown"


def _fingerprint(provider: Any) -> str:
    fn = getattr(provider, "key_fingerprint", None)
    return fn() if callable(fn) else "n/a"


def cmd_run(args: argparse.Namespace) -> int:
    from mproc.runner import DiskCache, Engine, RetryPolicy

    cfg = load_config(args.config)
    run_cfg = cfg.run

    # ---- 조립: 설정 → 부품 -------------------------------------------------
    dataset = build_dataset_source(cfg.dataset).load()
    if args.limit:
        dataset = sample_dataset(dataset, args.limit, seed=run_cfg.seed)
    renderer = build_renderer(cfg.prompt)
    provider = build_provider(cfg.provider)
    parser = build_parser(cfg.parser)
    scorers = build_scorers(cfg.scorers)
    needs_media = any(c.media for c in dataset.cases)
    media_store = build_media_store(cfg.media or ({} if needs_media else None))

    engine = Engine(
        provider=provider,
        concurrency=args.concurrency or run_cfg.concurrency,
        retry=RetryPolicy(max_attempts=run_cfg.max_attempts),
        cache=DiskCache(run_cfg.cache_dir) if run_cfg.cache_dir else None,
        cache_mode=args.cache_mode or run_cfg.cache_mode,
        budget_usd=args.max_cost if args.max_cost is not None else run_cfg.max_cost_usd,
        rate_limit=run_cfg.rate_limit,
    )

    run_id = args.resume or new_run_id()
    store = JsonlStore(root=args.out or run_cfg.output_dir, run_id=run_id)

    manifest = RunManifest(
        run_id=run_id,
        name=run_cfg.name,
        started_at=utcnow(),
        config=cfg.model_dump(exclude={"source_path"}),
        config_hash=cfg.hash(),
        code_version=_code_version(),
        dataset={
            "name": dataset.name,
            "version": dataset.version,
            "size": str(len(dataset.cases)),
        },
        provider={
            **{k: v for k, v in cfg.provider.items() if k != "api_key"},
            "id": getattr(provider, "id", "?"),
            "key_fingerprint": _fingerprint(provider),
        },
        prompt_version=getattr(renderer, "version", None),
        seed=run_cfg.seed,
    )

    if args.resume and store.manifest_path().exists():
        # 이어하는 실행이다. 언제 시작한 실행인지를 덮어쓰지 않는다.
        previous = store.load_manifest()
        manifest.started_at = previous.started_at

    # ---- 실행 전 확인 ------------------------------------------------------
    print(f"\n$ mproc run {args.config}\n")
    _line("설정 로딩", args.config)
    _line("데이터셋", f"{dataset.name} {dataset.version} — {len(dataset.cases)} 케이스")
    _line("프로바이더", manifest.provider["id"])
    _line("프롬프트", manifest.prompt_version or "-")
    _line("채점자", ", ".join(getattr(s, "name", "?") for s in scorers) or "없음")
    if media_store is not None:
        _line("미디어", f"긴 변 상한 {media_store.max_edge}px · 캐시 {media_store.cache_dir}")
    if engine.budget.max_usd:
        _line("예산 상한", f"${engine.budget.max_usd:.2f}")
    _line("실행 ID", run_id + ("  (이어하기)" if args.resume else ""))
    print()

    if args.dry_run:
        print("--dry-run — 모델을 부르지 않고 여기서 멈춘다.")
        return 0

    progress = Progress(
        total=len(dataset.cases),
        budget_usd=args.max_cost if args.max_cost is not None else run_cfg.max_cost_usd,
        concurrency=engine.concurrency,
    )
    engine.on_event = progress.on_event

    result = asyncio.run(
        run_pipeline(
            dataset=dataset,
            renderer=renderer,
            engine=engine,
            store=store,
            manifest=manifest,
            parser=parser,
            scorers=scorers,
            params=GenParams(**cfg.params),
            media_store=media_store,
            resume=bool(args.resume),
        )
    )
    progress.close()

    # ---- 끝난 뒤 ----------------------------------------------------------
    totals = result.as_totals()
    print()
    _line("완료", f"{result.records}/{result.cases} 케이스 · ${result.cost_usd:.4f}")
    if result.skipped:
        _line(
            "이번 세션",
            f"{result.written}건 실행 · {result.skipped}건 건너뜀 · "
            f"{result.duration_s:.1f}초 · ${result.session_cost_usd:.4f}",
        )
    else:
        _line("이번 세션", f"{result.duration_s:.1f}초")
    for name, value in result.scores.items():
        ci = totals.get(f"{name}_ci95")
        # 구간이 없으면 흔들림을 개선으로 착각한다.
        span = f"  [{ci[0]:.3f}, {ci[1]:.3f}]" if ci else ""
        _line(name, f"{value:.3f}{span}")
    _line("파싱 실패율", f"{totals['parse_failure_rate']:.3f}")
    if totals.get("p95_latency_ms"):
        _line("p95 지연", f"{totals['p95_latency_ms']}ms")
    _print_slices(result, totals)
    if result.failed:
        _line("호출 실패", str(result.failed))
    if result.stopped_reason:
        _line("중단", result.stopped_reason)
    print()
    _line("결과", str(store.results_path()))
    _line("이어하기", f"mproc run {args.config} --resume {run_id}")
    print()

    if result.stopped_reason:
        return 1

    # 설정에 게이트가 있으면 판정까지 하고 끝낸다. CI는 명령 하나로 빨강/초록이어야 한다.
    if cfg.gate:
        gate_result = _judge(store, run_id, cfg.gate, baseline_name=args.baseline)
        _print_gate(gate_result)
        if args.report:
            _write_report(store, run_id, cfg.gate, gate_result, Path(args.report))
        return gate_result.exit_code
    return 0


def cmd_runs(args: argparse.Namespace) -> int:
    store = JsonlStore(root=args.out or "runs")
    runs = store.list_runs()
    if not runs:
        print("실행 기록이 없다.")
        return 0

    summaries = []
    for run_id in runs[-args.limit :]:
        try:
            summaries.append(build_summary(store.load_manifest(run_id)))
        except (OSError, ValueError):
            continue
    print()
    print(leaderboard(summaries, metric=args.metric))
    print()
    return 0


# --------------------------------------------------------------------- 판정 · 비교 · 리포트


def cmd_gate(args: argparse.Namespace) -> int:
    """모델을 다시 부르지 않고 판정만 한다. 임계값을 고쳤을 때 쓴다."""
    cfg = load_config(args.config)
    store = JsonlStore(root=args.out or cfg.run.output_dir)
    run_id = args.run or (store.list_runs() or [None])[-1]
    if run_id is None:
        print("판정할 실행이 없다.")
        return 2

    print(f"\n$ mproc gate {args.config} --run {run_id}\n")
    result = _judge(store, run_id, cfg.gate or {}, baseline_name=args.baseline)
    _print_gate(result)
    if args.report:
        _write_report(store, run_id, cfg.gate or {}, result, Path(args.report))
    return result.exit_code


def cmd_compare(args: argparse.Namespace) -> int:
    store = JsonlStore(root=args.out or "runs")
    before = _summary_of(store, args.baseline_run, args.out)
    after = _summary_of(store, args.current_run, args.out)
    if before is None or after is None:
        missing = args.baseline_run if before is None else args.current_run
        print(f"찾을 수 없다: {missing}")
        return 2
    print()
    print(format_diff(diff_runs(before, after)))
    print()
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    root = args.out or "runs"
    store = JsonlStore(root=root)
    run_id = args.run_id or (store.list_runs() or [None])[-1]
    if run_id is None:
        print("리포트를 만들 실행이 없다.")
        return 2

    gate_spec: dict[str, Any] = {}
    if args.config:
        gate_spec = load_config(args.config).gate or {}
    if args.baseline:
        gate_spec = {**gate_spec, "baseline": args.baseline}

    result = _judge(store, run_id, gate_spec) if gate_spec else None
    path = Path(args.output) if args.output else store.run_dir(run_id) / "report.html"
    _write_report(store, run_id, gate_spec, result, path)
    return 0 if result is None else result.exit_code


def cmd_baseline(args: argparse.Namespace) -> int:
    root = args.out or "runs"
    baselines = BaselineStore(root)

    if args.action == "list":
        names = baselines.names()
        if not names:
            print("정해 둔 베이스라인이 없다.")
            return 0
        for name in names:
            data = baselines.load(name) or {}
            totals = data.get("totals") or {}
            metric = (totals.get("scorers") or [None])[0]
            score = f"  {metric}={totals[metric]:.4f}" if metric in totals else ""
            stamp = data.get("promoted_at", "")
            print(f"{name:<20} {data.get('promoted_from', '?')}  {stamp}{score}")
        return 0

    if args.action == "drop":
        print("지웠다." if baselines.remove(args.name) else f"없다: {args.name}")
        return 0

    # promote
    store = JsonlStore(root=root)
    run_id = args.run_id or (store.list_runs() or [None])[-1]
    if run_id is None:
        print("승격할 실행이 없다.")
        return 2
    summary = _summary_of(store, run_id, root)
    if summary is None:
        print(f"실행을 찾을 수 없다: {run_id}")
        return 2

    name = args.name or summary.get("name") or "default"
    path = baselines.promote(name, summary)
    totals = summary.get("totals") or {}
    print(f"\n베이스라인 '{name}' <- {run_id}")
    for metric in totals.get("scorers") or []:
        _line(metric, f"{totals[metric]:.4f}")
    _line("파일", str(path))
    print()
    return 0


# --------------------------------------------------------------------- 판정 뒷일


def _summary_of(store: JsonlStore, run_id: str, root: str | None) -> dict[str, Any] | None:
    """실행 ID 또는 베이스라인 이름 -> 요약. 둘 다 받는 이유는 사람이 섞어 쓰기 때문이다."""
    if store.manifest_path(run_id).exists():
        return build_summary(store.load_manifest(run_id), store.load_records(run_id))
    try:
        return BaselineStore(root or "runs").load(run_id)
    except ValueError:
        return None


def _judge(
    store: JsonlStore,
    run_id: str,
    gate_spec: dict[str, Any],
    *,
    baseline_name: str | None = None,
) -> GateResult:
    current = build_summary(store.load_manifest(run_id), store.load_records(run_id))
    if baseline_name:
        # --baseline은 이름만 주는 게 아니라 "비교하라"는 뜻이다.
        # 이걸 설정에 넣어 주지 않으면 드리프트 검사가 조용히 빠진다.
        gate_spec = {**gate_spec, "baseline": baseline_name}

    wanted = gate_spec.get("baseline")
    baseline = _summary_of(store, wanted, str(store.root)) if wanted else None
    if wanted and baseline is None:
        print(f"  경고: 베이스라인 '{wanted}'을 찾을 수 없다.")
    return build_gate(gate_spec).evaluate(current, baseline or {})


_VERDICT = {0: "통과 — 배포를 막지 않는다", 1: "막혔다", 2: "비교 불가 — 판정하지 않았다"}


def _print_gate(result: GateResult) -> None:
    for v in result.violations:
        print(f"  [{v.kind}] {v.message}")
    for v in result.warnings:
        print(f"  (경고) [{v.kind}] {v.message}")
    if result.newly_failing:
        _line("실패로 뒤집힘", f"{len(result.newly_failing)}건")
    if result.newly_passing:
        _line("통과로 뒤집힘", f"{len(result.newly_passing)}건")
    print()
    _line("게이트", _VERDICT.get(result.exit_code, "?"))
    print()


def _write_report(
    store: JsonlStore,
    run_id: str,
    gate_spec: dict[str, Any],
    result: GateResult | None,
    path: Path,
) -> None:
    records = list(store.load_records(run_id))
    summary = build_summary(store.load_manifest(run_id), records)
    wanted = gate_spec.get("baseline")
    baseline = _summary_of(store, wanted, str(store.root)) if wanted else None

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        render_report(summary, baseline=baseline, gate=result, records=records),
        encoding="utf-8",
    )
    _line("리포트", str(path))


def _print_slices(result: Any, totals: dict[str, Any]) -> None:
    """가장 나쁜 슬라이스부터. 평균은 문제를 숨긴다."""
    from mproc.aggregators import worst_slices

    metric = next(iter(result.scores), None)
    if not metric or not totals.get("by_tag"):
        return
    worst = worst_slices(totals, metric, limit=3)
    if len(totals["by_tag"]) < 2:
        return
    summary = " · ".join(
        f"{tag} {stats[metric]:.3f} (n={stats['n']})" for tag, stats in worst
    )
    _line(f"낮은 {metric}", summary)


def _line(label: str, value: str) -> None:
    print(f"  {label:<12} {value}")


def build_parser_args() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mproc", description="LLM/VLM 평가 실행기")
    p.add_argument("-v", "--verbose", action="store_true", help="디버그 로그")
    sub = p.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="설정 파일로 한 번 실행한다")
    run.add_argument("config", type=Path)
    run.add_argument("--resume", metavar="RUN_ID", help="중단된 실행을 이어한다")
    run.add_argument("--limit", type=int, help="앞의 N개만 (골고루 뽑는다)")
    run.add_argument("--concurrency", type=int, help="설정을 덮어쓴다")
    run.add_argument(
        "--cache-mode", choices=["read_write", "read_only", "off", "refresh"],
        help="설정을 덮어쓴다",
    )
    run.add_argument("--max-cost", type=float, metavar="USD", help="예산 상한 (설정을 덮어쓴다)")
    run.add_argument("--out", help="결과를 쌓을 폴더 (기본 runs/)")
    run.add_argument("--dry-run", action="store_true", help="조립만 하고 모델을 부르지 않는다")
    run.add_argument("--baseline", help="비교 기준 (설정의 gate.baseline을 덮어쓴다)")
    run.add_argument("--report", metavar="PATH", help="판정 결과를 HTML로도 남긴다")
    run.set_defaults(func=cmd_run)

    runs = sub.add_parser("runs", help="지난 실행 목록 (리더보드)")
    runs.add_argument("--limit", type=int, default=20)
    runs.add_argument("--metric", help="정렬 기준 지표")
    runs.add_argument("--out", help="실행 폴더 (기본 runs/)")
    runs.set_defaults(func=cmd_runs)

    gate = sub.add_parser("gate", help="모델을 다시 부르지 않고 판정만 한다")
    gate.add_argument("config", type=Path)
    gate.add_argument("--run", metavar="RUN_ID", help="생략하면 가장 최근 실행")
    gate.add_argument("--baseline", help="설정의 gate.baseline을 덮어쓴다")
    gate.add_argument("--report", metavar="PATH", help="판정 결과를 HTML로도 남긴다")
    gate.add_argument("--out", help="실행 폴더")
    gate.set_defaults(func=cmd_gate)

    compare = sub.add_parser("compare", help="두 실행의 차이 (베이스라인 이름도 받는다)")
    compare.add_argument("baseline_run", metavar="기준")
    compare.add_argument("current_run", metavar="현재")
    compare.add_argument("--out", help="실행 폴더")
    compare.set_defaults(func=cmd_compare)

    report = sub.add_parser("report", help="HTML 한 장 — 바깥을 부르지 않는다")
    report.add_argument("run_id", nargs="?", help="생략하면 가장 최근 실행")
    report.add_argument("--config", type=Path, help="게이트 판정도 같이 싣는다")
    report.add_argument("--baseline", help="비교 기준")
    report.add_argument("-o", "--output", help="기본 runs/<id>/report.html")
    report.add_argument("--out", help="실행 폴더")
    report.set_defaults(func=cmd_report)

    baseline = sub.add_parser("baseline", help="기준으로 삼을 실행 관리")
    bsub = baseline.add_subparsers(dest="action", required=True)
    promote = bsub.add_parser("promote", help="이 실행을 기준으로 삼는다")
    promote.add_argument("run_id", nargs="?", help="생략하면 가장 최근 실행")
    promote.add_argument("--name", help="기준 이름 (기본: 실행 이름)")
    promote.add_argument("--out", help="실행 폴더")
    promote.set_defaults(func=cmd_baseline)
    blist = bsub.add_parser("list", help="정해 둔 기준들")
    blist.add_argument("--out", help="실행 폴더")
    blist.set_defaults(func=cmd_baseline)
    drop = bsub.add_parser("drop", help="기준 하나를 지운다")
    drop.add_argument("name")
    drop.add_argument("--out", help="실행 폴더")
    drop.set_defaults(func=cmd_baseline)

    return p


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        # 한국어 Windows 콘솔은 cp949다. 출력할 수 없는 글자 하나로 죽지 않게 한다.
        sys.stdout.reconfigure(errors="replace")

    args = build_parser_args().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        print("\n중단됨. 지금까지의 결과는 저장되어 있다 — --resume으로 이어할 수 있다.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
