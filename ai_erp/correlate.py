"""把 Session 和 Commit 关联成 Task —— ROI 计算的最小单元。

这是 1(a)"投入/成本 ↔ 实际产出"关系的落点。关联优先级：
  1) 显式标识：commit trailer 的 session_id / session 的 task_id 对得上 -> 强关联
  2) 时间窗 + 项目：提交时间落在某会话窗口内、且项目一致 -> 弱关联
没有任何提交命中的会话，照样建成 Task（它就是后面要被标"零价值"的重点对象）。
"""
from __future__ import annotations

from collections import defaultdict
from typing import Dict, List

from .models import Commit, Dataset, Session, Task, make_task_id, within


def _project_key(s: Session) -> str:
    return s.project or s.cwd or "unknown"


def correlate(dataset: Dataset, grace_min: int = 30) -> List[Task]:
    sessions = dataset.sessions
    commits = dataset.commits

    # 会话索引：按显式 id 和按项目分组
    by_explicit: Dict[str, Session] = {}
    by_project: Dict[str, List[Session]] = defaultdict(list)
    for s in sessions:
        for key in filter(None, [s.session_id, s.task_id]):
            by_explicit[key] = s
        by_project[_project_key(s)].append(s)

    assigned_commit: Dict[str, Session] = {}  # commit.sha -> session

    # 第一轮：显式标识强关联
    for c in commits:
        if c.session_id and c.session_id in by_explicit:
            assigned_commit[c.sha] = by_explicit[c.session_id]

    # 第二轮：时间窗 + 项目 弱关联
    for c in commits:
        if c.sha in assigned_commit:
            continue
        candidates = by_project.get(c.project, [])
        best = None
        for s in candidates:
            if within(c.timestamp, s.start, s.end, grace_min):
                # 取窗口结束时间最接近提交的会话
                if best is None or (s.end and best.end and s.end >= best.end):
                    best = s
        if best is not None:
            assigned_commit[c.sha] = best

    # 按会话聚合提交
    commits_by_session: Dict[str, List[Commit]] = defaultdict(list)
    for c in commits:
        s = assigned_commit.get(c.sha)
        if s is not None:
            commits_by_session[s.session_id].append(c)

    # 一个会话 = 一个 Task（MVP 粒度）；带 task_id 的同 id 会话合并
    grouped: Dict[str, List[Session]] = defaultdict(list)
    for s in sessions:
        key = s.task_id or s.session_id
        grouped[key].append(s)

    tasks: List[Task] = []
    for key, sess_list in grouped.items():
        project = _project_key(sess_list[0])
        title = next((s.task_title for s in sess_list if s.task_title), None)
        if not title:
            # 用第一条 user prompt 的首行当标题
            for s in sess_list:
                if s.user_prompts:
                    title = s.user_prompts[0].splitlines()[0][:80]
                    break
        title = title or f"session {key[:8]}"

        task_commits: List[Commit] = []
        for s in sess_list:
            task_commits.extend(commits_by_session.get(s.session_id, []))

        tasks.append(Task(
            id=make_task_id(key, project),
            title=title,
            project=project,
            sessions=sess_list,
            commits=task_commits,
        ))

    # 未关联到任何会话的"孤儿提交"也别丢：归到对应项目一个汇总任务，
    # 这样产出侧总账是平的（避免低估 ROI）。
    orphan = [c for c in commits if c.sha not in assigned_commit]
    by_proj_orphan: Dict[str, List[Commit]] = defaultdict(list)
    for c in orphan:
        by_proj_orphan[c.project].append(c)
    for proj, clist in by_proj_orphan.items():
        tasks.append(Task(
            id=make_task_id("orphan", proj),
            title=f"[未关联会话的提交] {proj}",
            project=proj,
            sessions=[],
            commits=clist,
            notes=["这些提交没匹配到 AI 会话，可能是人工提交或日志缺失。"],
        ))

    return tasks
