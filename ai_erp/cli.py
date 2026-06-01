"""命令行入口： aierp <命令> [选项]

数据来源（三选一，按优先级）：
  --dataset FILE        直接读预处理好的 JSON（含 sessions + commits）
  --claude-dir DIR + --repo DIR ...   从真实 Claude 日志 + Git 仓库现采
  --demo                用内置示例数据（无需任何真实数据即可体验）

命令：
  summary    投入↔产出总览          (需求 1a)
  zoom       Zoom In/Out 分层钻取    (需求 1c)
  flag       标出完全没价值的任务     (零价值标记)
  optimize   高消耗任务优化建议       (需求 2)
  tier       难度分级 + 降配建议      (需求 3a)
  abtest     日常任务 A/B 测试        (需求 3b)
  all        一次性输出全部报表
  ingest     采集并导出为 dataset JSON（便于复用/CI）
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
            print("找不到示例数据，请用 --dataset 指定，或先生成示例。", file=sys.stderr)
            sys.exit(2)
        return Dataset.from_dict(json.loads(SAMPLE.read_text(encoding="utf-8")))

    if args.dataset:
        return Dataset.from_dict(json.loads(Path(args.dataset).read_text(encoding="utf-8")))

    # 现采：Claude 日志 + 若干 git 仓库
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
    p.add_argument("--dataset", help="预处理好的 dataset JSON")
    p.add_argument("--demo", action="store_true", help="使用内置示例数据")
    p.add_argument("--claude-dir", help="Claude 日志目录(默认 ~/.claude/projects)")
    p.add_argument("--repo", action="append", help="git 仓库路径(可多次)")
    p.add_argument("--commits-json", action="append", help="预导出的 commits JSON(可多次)")
    p.add_argument("--project", help="只看某个项目(子串匹配)")
    p.add_argument("--since", help="git 时间范围, 如 '30 days ago'")
    p.add_argument("--author", help="git 作者过滤")
    p.add_argument("--json", action="store_true", help="以 JSON 输出(部分命令支持)")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aierp", description="AI ERP · 把 token maxing 变成 ROI maxing")
    sub = p.add_subparsers(dest="cmd", required=True)

    for name in ["summary", "flag", "optimize", "tier", "abtest", "all"]:
        sp = sub.add_parser(name)
        _add_source_args(sp)
        if name in ("optimize",):
            sp.add_argument("--top", type=int, default=10, help="分析前 N 个高消耗任务")
        if name == "abtest":
            sp.add_argument("--min-size", type=int, default=4, help="每组最小样本量")

    zp = sub.add_parser("zoom")
    _add_source_args(zp)
    zp.add_argument("--level", default="project",
                    choices=["portfolio", "project", "task", "session"])
    zp.add_argument("--into", help="Zoom In 到某个项目(子串匹配)")

    ip = sub.add_parser("ingest")
    _add_source_args(ip)
    ip.add_argument("-o", "--out", required=True, help="导出 dataset JSON 路径")

    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)

    if args.cmd == "ingest":
        ds = _load_dataset(args)
        Path(args.out).write_text(
            json.dumps(ds.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已导出 {len(ds.sessions)} 个会话 / {len(ds.commits)} 个提交 -> {args.out}")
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
