"""Command-line entry point: aierp <command> [options]

Data source (pick one, by priority):
  --dataset FILE        read a pre-built JSON (sessions + commits)
  --claude-dir DIR + --repo DIR ...   collect live from Claude logs + Git repos
  --demo                use the bundled sample data (try it with no real data)

Commands:
  summary    cost <-> outcome overview        (req 1a)
  zoom       Zoom In/Out by level             (req 1c)
  flag       tasks with no recorded outcome   (review target)
  optimize   suggestions for costly tasks     (req 2)
  tier       difficulty tiering + downgrade   (req 3a)
  abtest     A/B test routine tasks           (req 3b)
  all        print every report at once
  ingest     collect and export a dataset JSON (reuse / CI)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from . import report
from .analyze import analyze
from .ingest import (
    load_commits_from_git,
    load_commits_from_json,
    load_sessions_from_dir,
)
from .models import Commit, Dataset

SAMPLE = Path(__file__).resolve().parent.parent / "examples" / "sample_dataset.json"


def _load_dataset(args) -> Dataset:
    if getattr(args, "demo", False) or (not args.dataset and not args.claude_dir):
        if not SAMPLE.exists():
            print("No sample data found. Pass --dataset, or generate the sample first.",
                  file=sys.stderr)
            sys.exit(2)
        return Dataset.from_dict(json.loads(SAMPLE.read_text(encoding="utf-8")))

    if args.dataset:
        return Dataset.from_dict(json.loads(Path(args.dataset).read_text(encoding="utf-8")))

    # Live collection: Claude logs + one or more git repos.
    sessions = load_sessions_from_dir(
        Path(args.claude_dir) if args.claude_dir else None,
        project=args.project,
    )
    commits: List[Commit] = []
    for repo in (args.repo or []):
        commits.extend(load_commits_from_git(
            Path(repo), since=args.since, author=args.author))
    for cjson in (args.commits_json or []):
        commits.extend(load_commits_from_json(Path(cjson)))
    return Dataset(sessions=sessions, commits=commits)


def _add_source_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--dataset", help="pre-built dataset JSON")
    p.add_argument("--demo", action="store_true", help="use the bundled sample data")
    p.add_argument("--claude-dir", help="Claude log dir (default ~/.claude/projects)")
    p.add_argument("--repo", action="append", help="git repo path (repeatable)")
    p.add_argument("--commits-json", action="append", help="pre-exported commits JSON (repeatable)")
    p.add_argument("--project", help="only this project (substring match)")
    p.add_argument("--since", help="git time range, e.g. '30 days ago'")
    p.add_argument("--author", help="git author filter")
    p.add_argument("--json", action="store_true", help="JSON output (where supported)")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aierp",
                                description="AI ERP · move from token maxing to ROI maxing")
    sub = p.add_subparsers(dest="cmd", required=True)

    for name in ["summary", "flag", "optimize", "tier", "abtest", "all"]:
        sp = sub.add_parser(name)
        _add_source_args(sp)
        if name == "optimize":
            sp.add_argument("--top", type=int, default=10, help="analyze the top N costly tasks")
        if name == "abtest":
            sp.add_argument("--min-size", type=int, default=4, help="min samples per group")

    zp = sub.add_parser("zoom")
    _add_source_args(zp)
    zp.add_argument("--level", default="project",
                    choices=["portfolio", "project", "task", "session"])
    zp.add_argument("--into", help="Zoom In to a project (substring match)")

    ip = sub.add_parser("ingest")
    _add_source_args(ip)
    ip.add_argument("-o", "--out", required=True, help="output dataset JSON path")

    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)

    if args.cmd == "ingest":
        ds = _load_dataset(args)
        Path(args.out).write_text(
            json.dumps(ds.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Exported {len(ds.sessions)} sessions / {len(ds.commits)} commits -> {args.out}")
        return 0

    dataset = _load_dataset(args)
    tasks = analyze(dataset)

    if args.cmd == "summary":
        if args.json:
            print(json.dumps([t.to_dict() for t in tasks], ensure_ascii=False, indent=2))
        else:
            print(report.render_summary(tasks))
    elif args.cmd == "zoom":
        if args.json:
            from .zoom import build_tree
            print(json.dumps(build_tree(tasks).to_dict(), ensure_ascii=False, indent=2))
        else:
            print(report.render_zoom(tasks, level=args.level, target=args.into))
    elif args.cmd == "flag":
        print(report.render_flags(tasks))
    elif args.cmd == "optimize":
        print(report.render_optimize(tasks, top=args.top))
    elif args.cmd == "tier":
        print(report.render_tiering(tasks))
    elif args.cmd == "abtest":
        print(report.render_abtest(tasks, min_size=args.min_size))
    elif args.cmd == "all":
        print(report.render_full(tasks))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
