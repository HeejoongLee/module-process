"""명령줄 표면.

    mproc run <config>                단일 실행
    mproc run <config> --resume <id>  중단된 실행 이어하기
    mproc runs                        지난 실행 목록

`replay` · `sweep` · `compare` · `report` · `gate`는 M4~M6에서 붙는다.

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
from mproc.core import GenParams, RunManifest
from mproc.datasets import sample as sample_dataset
from mproc.experiments import run_pipeline
from mproc.observability import Progress
from mproc.registry import (
    build_dataset_source,
    build_media_store,
    build_parser,
    build_provider,
    build_renderer,
    build_scorers,
)
from mproc.storage import JsonlStore, new_run_id, utcnow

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

    return 1 if result.stopped_reason else 0


def cmd_runs(args: argparse.Namespace) -> int:
    store = JsonlStore(root=args.out or "runs")
    runs = store.list_runs()
    if not runs:
        print("실행 기록이 없다.")
        return 0
    print(f"{'실행 ID':<28} {'이름':<16} {'케이스':>6}  결과")
    for run_id in runs[-args.limit :]:
        try:
            m = store.load_manifest(run_id)
        except (OSError, ValueError):
            continue
        totals = m.totals or {}
        summary = " ".join(
            f"{k}={v}" for k, v in totals.items() if k not in ("duration_s", "written", "skipped")
        )
        print(f"{run_id:<28} {m.name:<16} {m.dataset.get('size', '?'):>6}  {summary}")
    return 0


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
    run.set_defaults(func=cmd_run)

    runs = sub.add_parser("runs", help="지난 실행 목록")
    runs.add_argument("--limit", type=int, default=20)
    runs.add_argument("--out", help="실행 폴더 (기본 runs/)")
    runs.set_defaults(func=cmd_runs)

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
