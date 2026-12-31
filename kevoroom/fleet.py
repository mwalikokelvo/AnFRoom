"""Fleet routing: which machine should run a job, and who may read whom.

Original KevoRoom slice adopting the pattern of a personal multi-machine
setup: one private network layer, one orchestration layer, and worker
machines with distinct jobs. The rules that matter, encoded plainly:

- Work runs on always-on workers, not on the controller laptop. A sleeping
  machine gets zero jobs, however capable it is.
- Capability is per machine: CI/VM work goes to the box that hosts VMs,
  Apple-platform builds only to Apple-silicon hardware (an Intel or Linux
  host cannot virtualise arm64 macOS).
- Access is asymmetric. The controller holds full access to workers;
  a worker may only *read* the controller, and only with explicit
  approval for that read. Workers get no access to each other by default.
- Routing explains itself: every decision carries human reasons, and a
  job with no eligible machine queues instead of silently landing on the
  wrong (or sleeping) box.

Stdlib only, no network, no credentials. This module decides placement;
transport (how a chosen machine is reached) stays with the runner layer.
"""
from __future__ import annotations

import html
import ipaddress
import json
import math
import os
import tempfile
from dataclasses import dataclass, field

# Job kinds a machine can declare. Apple kinds additionally require
# Apple-silicon hardware regardless of what a machine claims.
APPLE_KINDS = {"ios-build", "macos-build", "macos-vm"}
KNOWN_KINDS = APPLE_KINDS | {
    "agent-thread", "ci", "windows-vm", "linux-vm", "linux-desktop",
    "local-model", "overflow-compute",
}
ROLES = {"controller", "worker"}
ROUTING_MODES = {"prefer", "normal", "manual"}
ACCESS_LEVELS = {"full", "read-only"}
# Per-machine auto-routing weight (owner-declared): prefer wins ties,
# less-often only takes overflow, manual-only is never auto-picked
# (an explicit manual pin still honours it). Preferences, not quotas.
BALANCE_LEVELS = {"prefer", "normal", "less-often", "manual-only"}
_BALANCE_LOAD_PENALTY = {"prefer": -1, "normal": 0, "less-often": 2,
                         "manual-only": 0}
# A hand-typed last-seen is trusted for 15 minutes, labelled stale to
# one hour, then offline. It is never a live heartbeat.
MANUAL_ONLINE_SECONDS = 900
MANUAL_STALE_SECONDS = 3600



# Registry addresses live in the CGNAT private range 100.64.0.0/10 —
# the same range real mesh VPNs use — but here an address is a stable
# registry label only. Nothing in this module routes packets to it;
# reachability stays with whatever transport the runner already has.
PRIVATE_NET = ipaddress.ip_network("100.64.0.0/10")


def _require_id(value, what):
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError(f"{what} id must be a nonempty string")
    return value


def _require_bool(value, name):
    # A serialized "false" must never read as awake/approved.
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a boolean, got {value!r}")
    return value


def _require_time(value, name):
    """A finite nonnegative numeric clock value; never coerce strings/bools."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite nonnegative number")
    try:
        value = float(value)
    except OverflowError:
        raise ValueError(f"{name} must be a finite nonnegative number") from None
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be a finite nonnegative number")
    return value


def _require_private_address(address):
    if not isinstance(address, str):
        raise ValueError(f"address must be a string: {address!r}")
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        raise ValueError(f"not an IP address: {address!r}") from None
    if ip not in PRIVATE_NET:
        raise ValueError(f"address {address} is outside {PRIVATE_NET}")
    return str(ip)


def _validate_fleet(machines):
    """Unique ids or nothing computes: two machines sharing an id would
    collapse in the access matrix and conflate in routing/load."""
    seen = set()
    for m in machines:
        _require_id(m.id, "machine")
        if m.id in seen:
            raise ValueError(f"duplicate machine id: {m.id}")
        seen.add(m.id)
    return machines

@dataclass(frozen=True)
class Machine:
    id: str
    role: str = "worker"                 # controller | worker
    kind: str = "real"                   # real | virtual
    os: str = "linux"                    # linux | macos | windows
    arch: str = "x86_64"                 # x86_64 | arm64
    apple_silicon: bool = False
    always_on: bool = False
    awake: bool = True
    capabilities: frozenset = frozenset()
    load: int = 0                        # jobs already running
    address: str = ""                    # registry private-address label
    projects: frozenset = frozenset()    # project checkouts declared here
    health_note: str = ""                # why routing treats it as away
    balance: str = "normal"              # prefer|normal|less-often|manual-only
    often_offline: bool = False          # lid-closes machine: last resort
    watts: float | None = None           # declared draw; None = unknown

    def __post_init__(self):
        _require_id(self.id, "machine")
        for name in ("apple_silicon", "always_on", "awake", "often_offline"):
            _require_bool(getattr(self, name), name)
        if not isinstance(self.address, str):
            raise ValueError("address must be a string")
        if self.address:
            _require_private_address(self.address)
        if not isinstance(self.os, str) or self.os not in {
                "linux", "macos", "windows"}:
            raise ValueError(f"unknown os: {self.os!r}")
        if not isinstance(self.arch, str) or self.arch not in {
                "x86_64", "arm64"}:
            raise ValueError(f"unknown arch: {self.arch!r}")
        if self.apple_silicon and (self.os != "macos"
                                   or self.arch != "arm64"):
            raise ValueError(
                "apple_silicon requires macos on arm64 hardware")
        if not isinstance(self.role, str) or self.role not in ROLES:
            raise ValueError(f"unknown role: {self.role}")
        if not isinstance(self.kind, str) or self.kind not in {
                "real", "virtual"}:
            raise ValueError(f"unknown kind: {self.kind}")
        if isinstance(self.capabilities, str) or not all(
                isinstance(c, str) for c in self.capabilities):
            raise ValueError("capabilities must be a list of strings")
        unknown = set(self.capabilities) - KNOWN_KINDS
        if unknown:
            raise ValueError(f"unknown capabilities: {sorted(unknown)}")
        if isinstance(self.projects, str) or not all(
                isinstance(x, str) and x and x == x.strip()
                for x in self.projects):
            raise ValueError("projects must be a list of nonempty names")
        if not isinstance(self.health_note, str):
            raise ValueError("health_note must be a string")
        if isinstance(self.load, bool) or not isinstance(self.load, int):
            raise ValueError("load must be an integer")
        if self.load < 0:
            raise ValueError("load cannot be negative")
        if not isinstance(self.balance, str) or \
                self.balance not in BALANCE_LEVELS:
            raise ValueError(f"unknown balance: {self.balance!r}")
        if self.watts is not None:
            watts = _require_time(self.watts, "watts")
            if watts > 10000:
                raise ValueError("watts must be at most 10000")
            object.__setattr__(self, "watts", watts)

    @property
    def eligible(self) -> bool:
        """A sleeping machine is never eligible, whatever it can do."""
        return self.awake


@dataclass(frozen=True)
class Job:
    """One thread/job to place. routing_mode: normal (best eligible),
    prefer (preferred_machine first, honest fallback), manual (pinned
    machine only, queue rather than fall back). access: read-only runs
    without a gate unless it must read the controller; full (write/run)
    always waits for approval before any dispatch."""
    id: str
    kind: str
    needs_controller_data: bool = False  # worker must read the controller
    prefer_always_on: bool = True
    project: str = ""                    # checkout the thread works in
    routing_mode: str = "normal"
    preferred_machine: str = ""
    pinned_machine: str = ""
    access: str = "read-only"

    def __post_init__(self):
        _require_id(self.id, "job")
        _require_bool(self.needs_controller_data, "needs_controller_data")
        _require_bool(self.prefer_always_on, "prefer_always_on")
        if self.kind not in KNOWN_KINDS:
            raise ValueError(f"unknown job kind: {self.kind}")
        if not isinstance(self.project, str) or self.project != self.project.strip():
            raise ValueError("project must be a trimmed string")
        if self.routing_mode not in ROUTING_MODES:
            raise ValueError(f"unknown routing_mode: {self.routing_mode!r}")
        if self.access not in ACCESS_LEVELS:
            raise ValueError(f"unknown access: {self.access!r}")
        for name in ("preferred_machine", "pinned_machine"):
            value = getattr(self, name)
            if value:
                _require_id(value, name)
        if self.routing_mode == "manual" and not self.pinned_machine:
            raise ValueError("manual routing needs pinned_machine")
        if self.routing_mode == "prefer" and not self.preferred_machine:
            raise ValueError("prefer routing needs preferred_machine")
        if self.routing_mode == "normal" and (
                self.preferred_machine or self.pinned_machine):
            raise ValueError("normal routing takes no preferred/pinned machine")
        if self.routing_mode == "manual" and self.preferred_machine:
            raise ValueError("manual routing takes pinned_machine only")
        if self.routing_mode == "prefer" and self.pinned_machine:
            raise ValueError("prefer routing takes preferred_machine only")


@dataclass
class Decision:
    job_id: str
    machine_id: str | None               # None => queued, nobody eligible
    approval_required: bool = False
    project: str = ""
    routing_mode: str = "normal"
    access: str = "read-only"
    reasons: list = field(default_factory=list)
    rejected: dict = field(default_factory=dict)  # machine_id -> why not


def _rejection(job: Job, m: Machine) -> str | None:
    if not m.awake:
        return m.health_note or "asleep — sleeping machines get zero jobs"
    if job.kind in APPLE_KINDS and not m.apple_silicon:
        return "Apple-platform work needs Apple-silicon hardware"
    if job.kind not in m.capabilities:
        return f"does not declare {job.kind}"
    if job.project and job.project not in m.projects:
        return f"does not declare a {job.project} checkout"
    return None


def _decision(job, machine_id, approval=False, reasons=None, rejected=None):
    return Decision(job.id, machine_id, approval, job.project,
                    job.routing_mode, job.access, reasons or [],
                    rejected or {})


def route(job: Job, machines: list[Machine]) -> Decision:
    """Pick the machine for one job, with reasons. Pure and deterministic."""
    _validate_fleet(machines)
    if not machines:
        return _decision(job, None, reasons=["fleet is empty — job queued"])
    rejected, candidates = {}, []
    for m in machines:
        why = _rejection(job, m)
        if why:
            rejected[m.id] = why
        else:
            candidates.append(m)
    if job.routing_mode == "manual":
        pin = job.pinned_machine
        if pin not in {m.id for m in machines}:
            return _decision(job, None, rejected=rejected, reasons=[
                f"manual pin {pin} is not in the fleet — job queued, "
                "no fallback in manual mode"])
        if pin in rejected:
            return _decision(job, None, rejected=rejected, reasons=[
                f"manual pin {pin} cannot run this thread: "
                f"{rejected[pin]} — job queued, no fallback in manual mode"])
        candidates = [m for m in candidates if m.id == pin]
    if job.routing_mode != "manual":
        auto = [m for m in candidates if m.balance != "manual-only"]
        for m in candidates:
            if m.balance == "manual-only":
                rejected[m.id] = ("manual-only balance: auto routing "
                                  "skips it (pin it manually)")
        candidates = auto
        steady = [m for m in candidates if not m.often_offline]
        if steady:
            for m in candidates:
                if m.often_offline:
                    rejected[m.id] = ("often offline: auto routing uses "
                                      "it only when nothing steadier "
                                      "can run the thread")
            candidates = steady
    if not candidates:
        return _decision(job, None, rejected=rejected, reasons=[
            f"no awake machine can run {job.kind} — job queued"])
    if job.needs_controller_data and not any(
            m.role == "controller" for m in machines):
        return _decision(job, None, rejected=rejected, reasons=[
            "needs controller data but no controller is "
            "declared in the fleet — job queued"])

    def rank(m: Machine):
        # Workers before the controller (its lid closes), always-on before
        # opportunistic, then least loaded, then id for determinism.
        return (
            0 if (job.routing_mode == "prefer"
                  and m.id == job.preferred_machine) else 1,
            0 if m.role == "worker" else 1,
            0 if (m.always_on or not job.prefer_always_on) else 1,
            m.load + _BALANCE_LOAD_PENALTY[m.balance],
            m.id,
        )

    winner = min(candidates, key=rank)
    reasons = [f"{winner.id} can run {job.kind} and is awake"]
    if job.project:
        reasons.append(f"declares a {job.project} checkout")
    if job.routing_mode == "manual":
        reasons.append(f"manual pin honoured: {winner.id} only")
    elif job.routing_mode == "prefer":
        if winner.id == job.preferred_machine:
            reasons.append(f"preferred machine {winner.id} was eligible")
        else:
            why = rejected.get(job.preferred_machine,
                               "a better-ranked eligible machine won")
            reasons.append(
                f"preferred {job.preferred_machine} not used ({why}); "
                f"fell back to {winner.id}")
    if winner.role == "worker":
        reasons.append("worker preferred over controller — work survives the lid closing")
    if winner.always_on:
        reasons.append("always-on machine")
    if winner.balance != "normal":
        reasons.append(f"balance weight: {winner.balance}")
    if winner.often_offline:
        reasons.append("often offline, but nothing steadier could run it")
    approval = False
    if job.access == "full":
        approval = True
        reasons.append("full access (write/run): approval required "
                       "before dispatch")
    if job.needs_controller_data and winner.role == "worker":
        approval = True
        reasons.append("needs controller data: read-only, approval "
                       "required before the read")
    if job.access == "read-only" and not approval:
        reasons.append("read-only access: no approval gate")
    return _decision(job, winner.id, approval, reasons, rejected)


def route_all(jobs: list[Job], machines: list[Machine]) -> list[Decision]:
    """Route a batch, counting each placement toward that machine's load."""
    _validate_fleet(machines)
    load = {m.id: m.load for m in machines}
    decisions = []
    for job in jobs:
        current = [Machine(**{**m.__dict__, "load": load[m.id]}) for m in machines]
        d = route(job, current)
        if d.machine_id:
            load[d.machine_id] += 1
        decisions.append(d)
    return decisions


def access_matrix(machines: list[Machine]) -> dict:
    """Who may do what to whom. Asymmetric by design.

    controller -> worker : full
    worker -> controller : read-only, approval required per read
    worker -> worker     : none by default
    self                 : full
    """
    _validate_fleet(machines)
    matrix = {}
    for src in machines:
        row = {}
        for dst in machines:
            if src.id == dst.id:
                row[dst.id] = "full"
            elif src.role == "controller" and dst.role == "worker":
                row[dst.id] = "full"
            elif src.role == "worker" and dst.role == "controller":
                row[dst.id] = "read-only+approval"
            else:
                row[dst.id] = "none"
        matrix[src.id] = row
    return matrix


def fleet_summary(machines: list[Machine]) -> dict:
    _validate_fleet(machines)
    return {
        "total": len(machines),
        "real": sum(1 for m in machines if m.kind == "real"),
        "virtual": sum(1 for m in machines if m.kind == "virtual"),
        "always_on": sum(1 for m in machines if m.always_on),
        "awake": sum(1 for m in machines if m.awake),
        "asleep": [m.id for m in machines if not m.awake],
        "power": _power_estimate(machines),
    }


def _power_estimate(machines):
    """Always-on draw from owner-declared watts only. Unknown stays
    unknown: the kWh figure covers declared machines only and is
    labelled partial when any always-on machine declares no watts."""
    declared = [m for m in machines if m.always_on and m.watts is not None]
    unknown = [m.id for m in machines
               if m.always_on and m.watts is None]
    watts = sum(m.watts for m in declared)
    return {"declared_watts": watts, "unknown_always_on": unknown,
            "est_kwh_month": round(watts * 730 / 1000, 2) if declared
            else None,
            "partial": bool(unknown),
            "note": "estimate from declared watts x 730h; "
                    "no watts declared = unknown, never invented"}


def render_board(machines: list[Machine], decisions: list[Decision],
                 health: dict | None = None) -> str:
    """Small self-contained HTML board: fleet, placements, access rules."""
    _validate_fleet(machines)
    s = fleet_summary(machines)
    esc = html.escape
    rows = []
    for m in machines:
        state = "24/7 · running" if (m.always_on and m.awake) else (
            "awake" if m.awake else "asleep · 0 jobs")
        caps = ", ".join(sorted(m.capabilities)) or "—"
        if m.balance != "normal":
            caps += f" · balance {m.balance}"
        if m.often_offline:
            caps += " · often offline"
        if m.watts is not None:
            caps += f" · {m.watts:g} W declared"
        if m.projects:
            caps += " · projects: " + ", ".join(sorted(m.projects))
        seen = (health or {}).get(m.id)
        if seen:
            state += (f" · last seen {seen['state']} "
                      "(manual entry — not a live heartbeat)")
        rows.append(
            f"<tr class='{'asleep' if not m.awake else ''}'><td><b>{esc(m.id)}</b>"
            f"<br><span>{esc(m.role)} · {esc(m.kind)} · {esc(m.os)}/{esc(m.arch)}"
            f"{' · Apple silicon' if m.apple_silicon else ''}"
            f"{' · ' + esc(m.address) if m.address else ''}</span></td>"
            f"<td>{esc(state)}</td><td>{esc(caps)}</td><td>{m.load}</td></tr>")
    placed = []
    for d in decisions:
        where = esc(d.machine_id) if d.machine_id else "<i>queued — no eligible machine</i>"
        gate = " · approval required" if d.approval_required else ""
        gate += f" · {esc(d.routing_mode)} · {esc(d.access)} access"
        if d.project:
            gate += f" · project {esc(d.project)}"
        placed.append(f"<li><b>{esc(d.job_id)}</b> → {where}{gate}"
                      f"<br><span>{esc('; '.join(d.reasons))}</span></li>")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fleet board</title><style>
body{{font-family:system-ui,sans-serif;margin:0;padding:24px;background:#0d1f16;color:#eef3ee}}
.card{{max-width:860px;margin:auto;background:rgba(255,255,255,.06);border:1px solid rgba(255,255,255,.14);
border-radius:18px;padding:24px;backdrop-filter:blur(8px)}}
h1{{margin:0 0 4px}} .sub{{opacity:.75;margin-bottom:18px}}
table{{width:100%;border-collapse:collapse;table-layout:fixed}} td,th{{padding:10px 8px;border-top:1px solid rgba(255,255,255,.12);text-align:left;overflow-wrap:anywhere;vertical-align:top}}
@media(max-width:520px){{body{{padding:12px}}.card{{padding:16px}}td,th{{padding:8px 4px;font-size:.9em}}}}
span{{opacity:.7;font-size:.85em}} .asleep{{opacity:.45}} li{{margin:10px 0}}
.rule{{margin-top:18px;padding:12px;border:1px solid rgba(212,175,55,.5);border-radius:12px}}
</style></head><body><div class="card">
<h1>Fleet board</h1><div class="sub">{s['total']} machines · {s['real']} real · {s['virtual']} virtual · {s['always_on']} always-on · {s['awake']} awake{' · est. ' + str(s['power']['est_kwh_month']) + ' kWh/month always-on (declared watts' + (', partial' if s['power']['partial'] else '') + ')' if s['power']['est_kwh_month'] is not None else ''}</div>
<table><tr><th>Machine</th><th>State</th><th>Can run</th><th>Load</th></tr>{''.join(rows)}</table>
<h2>Placements</h2><ul>{''.join(placed) or '<li>No jobs.</li>'}</ul>
<div class="rule">Access: controller → workers full · worker → controller read-only, approval per read · worker → worker none. Sleeping or stale-manual machines get zero jobs. Full access waits for approval; last-seen shown here is manual entry, not a live heartbeat.</div>
</div></body></html>"""


# --- Approval receipts -------------------------------------------------
# Routing only *flags* approval_required. A read of the controller by a
# worker additionally needs a receipt bound to that exact job, worker,
# controller and a short expiry, read-only. The runner must check
# validate_approval before the read; until a live runner does, this is
# structural policy only, not authenticated approval or proven enforcement.

MAX_APPROVAL_SECONDS = 3600

@dataclass(frozen=True)
class ApprovalReceipt:
    job_id: str
    worker_id: str
    controller_id: str
    scope: str = "read-only"
    issued_at: float = 0.0
    expires_at: float = 0.0
    nonce: str = ""


def issue_approval(decision: Decision, machines: list[Machine], *,
                   now: float, ttl_seconds: float = 300,
                   nonce: str = "") -> ApprovalReceipt:
    """Describe a flagged read for a known worker and single controller.

    The caller must already have user approval; this helper cannot establish it.
    """
    _validate_fleet(machines)
    if decision.approval_required is not True or not decision.machine_id:
        raise ValueError("decision does not require approval")
    _require_id(decision.job_id, "job")
    if not any(m.id == decision.machine_id and m.role == "worker" and m.awake
               for m in machines):
        raise ValueError("approval needs an awake registered worker")
    controllers = [m for m in machines if m.role == "controller"]
    if len(controllers) != 1:
        raise ValueError("approval needs exactly one controller")
    issued = _require_time(now, "now")
    ttl = _require_time(ttl_seconds, "ttl")
    if not 0 < ttl <= MAX_APPROVAL_SECONDS:
        raise ValueError("ttl must be positive and no more than one hour")
    expires = _require_time(issued + ttl, "expiry")
    if not 0 < expires - issued <= MAX_APPROVAL_SECONDS:
        raise ValueError("expiry must be later than issuance and within one hour")
    return ApprovalReceipt(
        job_id=decision.job_id, worker_id=decision.machine_id,
        controller_id=controllers[0].id, scope="read-only",
        issued_at=issued, expires_at=expires,
        nonce=str(nonce))


def validate_approval(receipt: ApprovalReceipt, *, job_id: str,
                      worker_id: str, controller_id: str, now: float,
                      scope: str = "read") -> tuple:
    """(ok, reason), checking structure, not authenticity or replay.

    The runner must enforce actual approval and bind it to one specific read.
    """
    if not isinstance(receipt, ApprovalReceipt):
        return False, "invalid approval receipt"
    try:
        for value in (job_id, worker_id, controller_id, receipt.job_id,
                      receipt.worker_id, receipt.controller_id):
            _require_id(value, "approval")
        current = _require_time(now, "now")
        issued = _require_time(receipt.issued_at, "issued_at")
        expires = _require_time(receipt.expires_at, "expires_at")
    except ValueError:
        return False, "invalid approval identity or time"
    if worker_id == controller_id:
        return False, "worker and controller must be distinct"
    if not 0 < expires - issued <= MAX_APPROVAL_SECONDS:
        return False, "invalid approval lifetime"
    if scope != "read" or receipt.scope != "read-only":
        return False, "approval covers read-only access only"
    if receipt.job_id != job_id:
        return False, "approval was issued for a different job"
    if receipt.worker_id != worker_id:
        return False, "approval was issued to a different worker"
    if receipt.controller_id != controller_id:
        return False, "approval was issued to a different controller"
    if current < issued:
        return False, "approval is not yet valid"
    if current >= expires:
        return False, "approval has expired"
    return True, "receipt structure valid"


# --- Node registry + health --------------------------------------------
# The private-networking equivalent that exists without an account or
# an install: a durable registry of nodes, each with a stable private
# address label, heartbeat freshness, and routing that only trusts
# nodes heard from recently. It is NOT a tunnel — see FLEET.md for the
# honest limits against a real mesh VPN.

class NodeRegistry:
    """Register nodes, track heartbeats, hand routing a live fleet."""

    def __init__(self):
        self._nodes = {}   # id -> {"machine": Machine, "last_seen": float|None}

    def register(self, machine: Machine, *, address: str = "",
                 now: float | None = None) -> Machine:
        _require_id(machine.id, "machine")
        last_seen = None if now is None else _require_time(now, "now")
        if machine.id in self._nodes:
            raise ValueError(f"duplicate machine id: {machine.id}")
        taken = {n["machine"].address for n in self._nodes.values()}
        addr = address or machine.address
        if addr:
            addr = _require_private_address(addr)
            if addr in taken:
                raise ValueError(f"address {addr} already registered")
        else:
            host = 2
            while str(PRIVATE_NET.network_address + host) in taken:
                host += 1
            addr = str(PRIVATE_NET.network_address + host)
        stored = Machine(**{**machine.__dict__, "address": addr})
        self._nodes[machine.id] = {
            "machine": stored,
            "last_seen": last_seen}
        return stored

    def unregister(self, machine_id: str) -> bool:
        return self._nodes.pop(machine_id, None) is not None

    def get(self, machine_id: str) -> Machine | None:
        node = self._nodes.get(machine_id)
        return node["machine"] if node else None

    def ids(self) -> list:
        return sorted(self._nodes)

    def heartbeat(self, machine_id: str, now: float) -> None:
        if machine_id not in self._nodes:
            raise ValueError(f"unknown node: {machine_id}")
        self._nodes[machine_id]["last_seen"] = _require_time(now, "now")

    def health(self, machine_id: str, now: float, *,
               stale_after: float = 90, offline_after: float = 600) -> str:
        """online | stale | offline | unknown (missing or invalid time)."""
        node = self._nodes.get(machine_id)
        if node is None:
            raise ValueError(f"unknown node: {machine_id}")
        if node["last_seen"] is None:
            return "unknown"
        try:
            current = _require_time(now, "now")
            seen = _require_time(node["last_seen"], "last_seen")
            stale_after = _require_time(stale_after, "stale_after")
            offline_after = _require_time(offline_after, "offline_after")
        except ValueError:
            return "unknown"
        if current < seen or stale_after > offline_after:
            return "unknown"
        age = current - seen
        if age <= stale_after:
            return "online"
        if age <= offline_after:
            return "stale"
        return "offline"

    def machines(self, now: float, **health_kw) -> list:
        """Routing requires both declared awake state and fresh heartbeat.

        Unknown, stale and offline nodes get zero jobs, like a sleeper.
        """
        out = []
        for mid in self.ids():
            m = self._nodes[mid]["machine"]
            awake = m.awake and self.health(mid, now, **health_kw) == "online"
            out.append(Machine(**{**m.__dict__, "awake": awake}))
        return out

    def idle_nodes(self, now: float, **health_kw) -> list:
        """Always-on, online, unloaded nodes — spare capacity that may
        take overflow. Borrowing is of our own machines only."""
        return [m.id for m in self.machines(now, **health_kw)
                if m.always_on and m.awake and m.load == 0
                and m.role == "worker"]

    def to_dict(self) -> dict:
        return {"nodes": [
            {**n["machine"].__dict__,
             "capabilities": sorted(n["machine"].capabilities),
             "projects": sorted(n["machine"].projects),
             "last_seen": n["last_seen"]}
            for n in (self._nodes[i] for i in self.ids())]}

    @classmethod
    def from_dict(cls, data: dict) -> "NodeRegistry":
        if not isinstance(data, dict) or not isinstance(data.get("nodes"), list):
            raise ValueError("registry data must be {'nodes': [...]}")
        reg = cls()
        for rec in data["nodes"]:
            if not isinstance(rec, dict):
                raise ValueError("node record must be an object")
            if not isinstance(rec.get("projects", []), list):
                raise ValueError("projects must be a list of strings")
            last_seen = rec.get("last_seen")
            machine = Machine(
                id=rec.get("id"), role=rec.get("role", "worker"),
                kind=rec.get("kind", "real"), os=rec.get("os", "linux"),
                arch=rec.get("arch", "x86_64"),
                apple_silicon=rec.get("apple_silicon", False),
                always_on=rec.get("always_on", False),
                awake=rec.get("awake", True),
                capabilities=frozenset(rec.get("capabilities") or ()),
                load=rec.get("load", 0), address=rec.get("address", ""),
                projects=frozenset(rec.get("projects") or ()),
                balance=rec.get("balance", "normal"),
                often_offline=rec.get("often_offline", False),
                watts=rec.get("watts"))
            reg.register(machine, now=last_seen)
        return reg

    def save(self, path: str) -> None:
        """Atomic JSON write (temp file + rename in the same folder)."""
        folder = os.path.dirname(os.path.abspath(path))
        fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self.to_dict(), fh, indent=2, sort_keys=True)
            os.replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    @classmethod
    def load(cls, path: str) -> "NodeRegistry":
        with open(path, encoding="utf-8") as fh:
            return cls.from_dict(json.load(fh))


# --- Room API surface ---------------------------------------------------
# The routing core above was unreachable from the running room: no tool,
# no endpoint, only imports in tests. These two handlers are the wired
# core journey — owner declares the fleet and jobs, gets placements with
# reasons (or the board HTML) back through the same dispatch as every
# other room tool. Placement only: nothing here dispatches work to a
# machine, opens a tunnel, or grants the flagged controller read.

_MACHINE_KEYS = {"id", "role", "kind", "os", "arch", "apple_silicon",
                 "always_on", "awake", "capabilities", "load", "address",
                 "projects", "last_seen", "balance", "often_offline",
                 "watts"}
_JOB_KEYS = {"id", "kind", "needs_controller_data", "prefer_always_on",
             "project", "routing_mode", "preferred_machine",
             "pinned_machine", "access"}


def manual_health(last_seen, now) -> str:
    """online | stale | offline | unknown for a hand-typed last-seen."""
    try:
        seen, current = _require_time(last_seen, "last_seen"), \
            _require_time(now, "now")
    except ValueError:
        return "unknown"
    if current < seen:
        return "unknown"
    age = current - seen
    if age <= MANUAL_ONLINE_SECONDS:
        return "online"
    if age <= MANUAL_STALE_SECONDS:
        return "stale"
    return "offline"


def _parse_fleet_args(args):
    if not isinstance(args, dict):
        raise ValueError("fleet args must be an object")
    machines_in, jobs_in = args.get("machines"), args.get("jobs", [])
    if not isinstance(machines_in, list) or not machines_in:
        raise ValueError("machines must be a nonempty list")
    if len(machines_in) > 64:
        raise ValueError("at most 64 machines per fleet")
    if not isinstance(jobs_in, list) or len(jobs_in) > 256:
        raise ValueError("jobs must be a list of at most 256")
    now = args.get("now")
    if now is not None:
        now = _require_time(now, "now")
    machines, health = [], {}
    for rec in machines_in:
        if not isinstance(rec, dict) or set(rec) - _MACHINE_KEYS:
            raise ValueError(f"bad machine record: {sorted(rec) if isinstance(rec, dict) else rec!r}")
        caps = rec.get("capabilities", [])
        if not isinstance(caps, list) or not all(isinstance(c, str) for c in caps):
            raise ValueError("capabilities must be a list of strings")
        projects = rec.get("projects", [])
        if not isinstance(projects, list) or not all(
                isinstance(x, str) for x in projects):
            raise ValueError("projects must be a list of strings")
        machines.append(Machine(
            id=rec.get("id"), role=rec.get("role", "worker"),
            kind=rec.get("kind", "real"), os=rec.get("os", "linux"),
            arch=rec.get("arch", "x86_64"),
            apple_silicon=rec.get("apple_silicon", False),
            always_on=rec.get("always_on", False),
            awake=rec.get("awake", True),
            capabilities=frozenset(caps), load=rec.get("load", 0),
            address=rec.get("address", ""),
            projects=frozenset(projects),
            balance=rec.get("balance", "normal"),
            often_offline=rec.get("often_offline", False),
            watts=rec.get("watts")))
        if rec.get("last_seen") is not None:
            if now is None:
                raise ValueError(
                    "now is required with a manual last_seen entry")
            seen = _require_time(rec["last_seen"], "last_seen")
            state = manual_health(seen, now)
            health[machines[-1].id] = {
                "last_seen": seen, "state": state,
                "source": "manual entry — not a live heartbeat"}
            if state != "online":
                m = machines[-1]
                machines[-1] = Machine(**{
                    **m.__dict__, "awake": False,
                    "health_note": f"manual last-seen is {state} — not a "
                                   "live heartbeat, zero jobs"})
    _validate_fleet(machines)
    if sum(1 for m in machines if m.role == "controller") > 1:
        raise ValueError("a fleet has at most one controller")
    addrs = [m.address for m in machines if m.address]
    if len(addrs) != len(set(addrs)):
        raise ValueError("duplicate machine address")
    jobs, seen = [], set()
    for rec in jobs_in:
        if not isinstance(rec, dict) or set(rec) - _JOB_KEYS:
            raise ValueError(f"bad job record: {sorted(rec) if isinstance(rec, dict) else rec!r}")
        job = Job(id=rec.get("id"), kind=rec.get("kind"),
                  needs_controller_data=rec.get("needs_controller_data", False),
                  prefer_always_on=rec.get("prefer_always_on", True),
                  project=rec.get("project", ""),
                  routing_mode=rec.get("routing_mode", "normal"),
                  preferred_machine=rec.get("preferred_machine", ""),
                  pinned_machine=rec.get("pinned_machine", ""),
                  access=rec.get("access", "read-only"))
        if job.id in seen:
            raise ValueError(f"duplicate job id: {job.id}")
        seen.add(job.id)
        jobs.append(job)
    return machines, jobs, health


def _require_owner(actor):
    if not isinstance(actor, dict) or actor.get("role") != "owner":
        raise PermissionError("fleet routing is owner only")


def api_route(actor, args) -> dict:
    """Owner-only placement for a declared fleet + job batch.

    Returns decisions with reasons/rejections, summary counts, the
    access matrix, idle always-on workers (spare capacity that may take
    overflow — our own machines only), and honest placed/queued counts.
    No cost or usage is invented: counts are this batch only.
    """
    _require_owner(actor)
    machines, jobs, health = _parse_fleet_args(args)
    decisions = route_all(jobs, machines)
    placed = {}
    for d in decisions:
        if d.machine_id:
            placed[d.machine_id] = placed.get(d.machine_id, 0) + 1
    return {
        "decisions": [{"job_id": d.job_id, "machine_id": d.machine_id,
                       "approval_required": d.approval_required,
                       "project": d.project,
                       "routing_mode": d.routing_mode,
                       "access": d.access,
                       "status": ("queued" if not d.machine_id else
                                  "awaiting-approval"
                                  if d.approval_required else "placed"),
                       "reasons": d.reasons, "rejected": d.rejected}
                      for d in decisions],
        "health": health,
        "summary": fleet_summary(machines),
        "access": access_matrix(machines),
        "idle_workers": [m.id for m in machines
                         if m.role == "worker" and m.always_on and m.awake
                         and m.load == 0],
        "placed": placed,
        "queued": sum(1 for d in decisions if not d.machine_id),
        "note": "placement only — no work dispatched, no tunnel opened, "
                "flagged controller reads still need approval",
    }


def api_board(actor, args) -> dict:
    """Owner-only fleet board HTML for the same declared fleet + jobs."""
    _require_owner(actor)
    machines, jobs, health = _parse_fleet_args(args)
    return {"html": render_board(machines, route_all(jobs, machines),
                                 health)}
