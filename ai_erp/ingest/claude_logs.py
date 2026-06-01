"""Parse Claude Code session logs (~/.claude/projects/<proj>/<session>.jsonl).

Each .jsonl file is one session; each line is one event. We care about:
  - assistant events: message.usage (token counts) and message.model
  - user events: the text (prompt; used for difficulty grading)
  - tool_use / tool_result (tool-call count, error/retry signal)

Parsing is best-effort: missing fields or bad lines are skipped so one bad
record can't break a whole batch. Field names vary slightly across Claude Code
versions, so several common shapes are handled.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from ..models import Session, TurnUsage, _parse_dt


def default_claude_dir() -> Path:
    """Claude Code's default log root."""
    return Path(os.path.expanduser("~/.claude/projects"))


def _extract_usage(usage: dict) -> Dict[str, int]:
    return {
        "input_tokens": int(usage.get("input_tokens", 0) or 0),
        "output_tokens": int(usage.get("output_tokens", 0) or 0),
        "cache_write_tokens": int(usage.get("cache_creation_input_tokens", 0) or 0),
        "cache_read_tokens": int(usage.get("cache_read_input_tokens", 0) or 0),
    }


def _content_text(content) -> str:
    """Extract plain text from message.content (handles str and block lists)."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
        return "\n".join(parts)
    return ""


def _count_blocks(content, block_type: str) -> int:
    if isinstance(content, list):
        return sum(
            1 for b in content
            if isinstance(b, dict) and b.get("type") == block_type
        )
    return 0


def _has_tool_error(content) -> bool:
    if isinstance(content, list):
        for b in content:
            if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("is_error"):
                return True
    return False


def parse_session_file(path: Path) -> Optional[Session]:
    """Parse a single session jsonl file."""
    session_id = path.stem
    project = path.parent.name
    cwd = ""
    task_id = None
    task_title = None
    turns: List[TurnUsage] = []
    prompts: List[str] = []
    tool_calls = 0
    retries = 0

    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None

    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue

        if ev.get("cwd") and not cwd:
            cwd = ev["cwd"]
        if ev.get("sessionId"):
            session_id = ev["sessionId"]
        # A Claude Code header / custom metadata may carry a task identity.
        meta = ev.get("meta") or ev.get("metadata") or {}
        if isinstance(meta, dict):
            task_id = task_id or meta.get("task_id") or meta.get("taskId")
            task_title = task_title or meta.get("task_title") or meta.get("title")

        etype = ev.get("type")
        msg = ev.get("message") or {}
        content = msg.get("content")
        ts = _parse_dt(ev.get("timestamp"))

        if etype == "user":
            text = _content_text(content)
            if text.strip():
                prompts.append(text.strip())
            # A tool error also counts as one unit of "retry pressure".
            if _has_tool_error(content):
                retries += 1
        elif etype == "assistant":
            usage = msg.get("usage") or {}
            model = msg.get("model", "") or ev.get("model", "")
            if usage:
                turns.append(TurnUsage(timestamp=ts, model=model, **_extract_usage(usage)))
            tool_calls += _count_blocks(content, "tool_use")

    if not turns and not prompts:
        return None

    return Session(
        session_id=session_id,
        project=project,
        cwd=cwd,
        turns=turns,
        user_prompts=prompts,
        tool_calls=tool_calls,
        retries=retries,
        task_id=task_id,
        task_title=task_title,
    )


def load_sessions_from_jsonl(paths: Iterable[Path]) -> List[Session]:
    out: List[Session] = []
    for p in paths:
        s = parse_session_file(Path(p))
        if s is not None:
            out.append(s)
    return out


def load_sessions_from_dir(root: Optional[Path] = None,
                           project: Optional[str] = None) -> List[Session]:
    """Recursively read all sessions under the Claude log directory.

    project: only read a given project directory (substring match on its name).
    """
    root = Path(root) if root else default_claude_dir()
    if not root.exists():
        return []
    files = sorted(root.glob("**/*.jsonl"))
    if project:
        files = [f for f in files if project in f.parent.name]
    return load_sessions_from_jsonl(files)
