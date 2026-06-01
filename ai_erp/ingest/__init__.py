"""Ingestion layer: read Claude Code session logs + Git commits into a Dataset."""
from .claude_logs import (
    load_sessions_from_dir,
    load_sessions_from_jsonl,
    default_claude_dir,
)
from .git_commits import load_commits_from_git, load_commits_from_json

__all__ = [
    "load_sessions_from_dir",
    "load_sessions_from_jsonl",
    "default_claude_dir",
    "load_commits_from_git",
    "load_commits_from_json",
]
