"""Persistent remote session planner for partner work.

Original implementation of a pattern studied Dec 26 2026: an agent
session that must survive sleep/timeout is started as a CLI inside a
named tmux session on an always-on host, from a universal workspace
that contains every repo (not from inside one repo), renamed to the
project so it is findable in recents/resume, with remote control
turned on so the same live session can be steered from phone, desktop
or another computer. One orchestrator session per project; subagents
and skills run under it.

This module only *plans*: it emits argv lists and checklists, never
executes, never opens a shell, never touches the network. The caller
(human or an approved runner) runs the plan. That keeps the planner
safe to call from any surface and makes every plan reviewable before
anything starts.
"""
import re
import shlex

AGENTS = ("claude", "codex", "generic")
STARTED_FROM = ("tmux-cli", "desktop-app", "mobile-app", "unknown")


def slugify(name):
    slug = re.sub(r"[^a-z0-9]+", "-", str(name).strip().lower()).strip("-")
    return slug or "project"


def session_names(project):
    """Deterministic names: tmux session, agent label, recents title."""
    slug = slugify(project)
    return {
        "tmux": "proj-" + slug,
        "label": str(project).strip() or slug,
        "recents_title": str(project).strip() or slug,
    }


def audit_session(started_from="unknown", in_tmux=False, host_always_on=None):
    """Sleep/timeout risk verdict for how a session was started.

    A session started in a desktop app keeps pieces tied to that app
    session; those pieces time out or sleep even on an always-on box.
    A CLI session inside tmux on an always-on host is the persistent
    shape. Anything else is named, never silently upgraded.
    """
    if started_from not in STARTED_FROM:
        raise ValueError("started_from must be one of %r" % (STARTED_FROM,))
    if host_always_on is not None and type(host_always_on) is not bool:
        raise ValueError("host_always_on must be True, False, or None")
    risks = []
    if started_from == "desktop-app":
        risks.append("desktop-started: parts stay tied to the desktop "
                     "session and can time out or sleep")
    if started_from == "mobile-app":
        risks.append("mobile-started: no persistent host session behind it")
    if not in_tmux:
        risks.append("not in tmux: closing the terminal ends the session")
    if host_always_on is None:
        risks.append("host uptime unknown: verify sleep/offline risk before relying on remote access")
    elif not host_always_on:
        risks.append("host not always-on: sleep/offline ends remote access")
    persistent = started_from == "tmux-cli" and in_tmux and host_always_on is True
    return {
        "persistent": persistent,
        "verdict": "persistent" if persistent else "at-risk",
        "risks": risks,
    }


def plan_session(project, workspace, repos, host="localhost",
                 agent="claude", present_repos=None, host_always_on=None):
    """Build the full start/attach/steer plan for one project.

    workspace: universal root containing every repo. Starting inside
    a single repo is flagged, not forbidden -- the plan still works,
    but the warning says what is lost (cross-repo context).
    repos: repo names the workspace should contain.
    present_repos: names actually present, if known; missing ones are
    named in warnings and in the pull-first checklist.
    host_always_on: caller-confirmed uptime status, or None if unknown.
    """
    if agent not in AGENTS:
        raise ValueError("agent must be one of %r" % (AGENTS,))
    if not isinstance(host, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", host):
        raise ValueError("host must be a plain hostname/alias, no options")
    names = session_names(project)
    workspace = str(workspace).rstrip("/") or "/"
    repos = [str(r) for r in repos]
    warnings = []
    base = workspace.rsplit("/", 1)[-1]
    if base in repos:
        warnings.append(
            "workspace is inside repo %r: start from the universal "
            "workspace so the agent can pull from every repo" % base)
    missing = []
    if present_repos is not None:
        missing = [r for r in repos if r not in set(present_repos)]
        if missing:
            warnings.append("repos missing from workspace: %s"
                            % ", ".join(missing))

    launch = {"claude": ["claude"], "codex": ["codex"],
              "generic": ["<agent-cli>"]}[agent]
    # A relative path beginning with a dash is a path, not a cd option.
    cd_path = "./" + workspace if workspace.startswith("-") else workspace
    inner = "cd %s && %s" % (shlex.quote(cd_path),
                             " ".join(map(shlex.quote, launch)))
    start = ["tmux", "new-session", "-A", "-s", names["tmux"], inner]
    if host != "localhost":
        start = ["ssh", "-t", host, " ".join(map(shlex.quote, start))]
    attach = ["tmux", "attach-session", "-t", names["tmux"]]
    if host != "localhost":
        attach = ["ssh", "-t", host, " ".join(map(shlex.quote, attach))]

    in_session = ["/rename " + names["label"]]
    if agent == "claude":
        in_session.append("/remote-control")
    elif agent == "codex":
        in_session.append("# steer from the Codex app/web: same "
                          "named session, host must stay awake")
    else:
        in_session.append("# enable this agent's remote steering, "
                          "if it has one")

    pull_first = [
        "git -C %s pull --ff-only" % shlex.quote(workspace.rstrip("/") + "/" + r)
        for r in repos if r not in missing
    ]
    return {
        "project": names["label"],
        "names": names,
        "host": host,
        "agent": agent,
        "workspace": workspace,
        "warnings": warnings,
        "missing_repos": missing,
        "start_argv": start,
        "attach_argv": attach,
        "in_session_steps": in_session,
        "pull_first": pull_first,
        "steer_from": ["terminal", "desktop app", "mobile app",
                       "another computer"],
        "audit": audit_session("tmux-cli", in_tmux=True,
                               host_always_on=host_always_on),
        "orchestrator_rule": "one orchestrator session per project; "
                             "subagents/skills run under it",
    }


def register_orchestrator(existing, plan):
    """One-orchestrator-per-project guard over a registry list.

    existing: list of plan dicts (or dicts with project/names).
    Returns (ok, reason). Re-registering the same session is a
    resume, not a conflict; a second live orchestrator for the same
    project is refused unless both host and session match.
    """
    for entry in existing:
        if slugify(entry.get("project", "")) != slugify(plan["project"]):
            continue
        entry_tmux = (entry.get("names") or {}).get("tmux")
        if (entry_tmux == plan["names"]["tmux"] and entry.get("host")
                and entry.get("host") == plan.get("host")):
            return True, "resume existing session %s" % entry_tmux
        return False, ("project %r already has orchestrator %s; "
                       "resume it instead of starting %s"
                       % (plan["project"], entry_tmux,
                          plan["names"]["tmux"]))
    return True, "new orchestrator %s" % plan["names"]["tmux"]


def recents(existing):
    """Recents/resume list: one row per project, newest naming first."""
    rows = []
    seen = set()
    for entry in existing:
        slug = slugify(entry.get("project", ""))
        if slug in seen:
            continue
        seen.add(slug)
        rows.append({
            "title": (entry.get("names") or {}).get(
                "recents_title", entry.get("project", slug)),
            "tmux": (entry.get("names") or {}).get("tmux", ""),
            "host": entry.get("host") or "unknown",
            "agent": entry.get("agent", "generic"),
        })
    return rows
