"""Command line for the eval suite (see evals/README.md).

    python -m scout.evalcli run [--live]        score the suite and store the run
    python -m scout.evalcli propose <company>   have a real model propose labels for one Company file
"""

import argparse
import asyncio
from pathlib import Path
from types import SimpleNamespace

from scout.config import Settings
from scout.db import make_engine, make_sessionmaker, run_migrations
from scout.evalrunner import propose_labels, run_eval
from scout.jobs import InlineJobQueue
from scout.wiring import build_dependencies


async def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="scout.evalcli")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="score the suite and store the run")
    run.add_argument("--live", action="store_true", help="call the real model instead of replaying")
    run.add_argument("--suite", type=Path, help="suite directory (default: evals/fixtures)")
    propose = sub.add_parser("propose", help="propose labels for one Company file")
    propose.add_argument("company_file", type=Path)
    args = parser.parse_args(argv)

    settings = Settings()
    if settings.run_migrations:
        await asyncio.to_thread(run_migrations, settings.database_url)
    engine = make_engine(settings.database_url)
    deps = build_dependencies(settings, InlineJobQueue())
    app = SimpleNamespace(
        state=SimpleNamespace(db=make_sessionmaker(engine), settings=settings, deps=deps)
    )
    try:
        if args.command == "propose":
            await propose_labels(app, args.company_file, deps.llm)
            print(f"Labels proposed in {args.company_file}; mark each `label: null` by hand.")
            return
        suite = args.suite or settings.evals_dir
        result = await run_eval(app, suite, llm=deps.llm if args.live else None)
        print(f"Run {result.id} ({result.mode}, {result.model}, {result.prompt_version})")
        for name in ("fact_precision", "hallucination_rate", "freshness_accuracy", "claim_check_pass_rate"):
            value = getattr(result, name)
            print(f"  {name}: {'n/a' if value is None else f'{value:.1%}'}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
