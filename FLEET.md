# Fleet routing

Outcome: every job lands on a machine that is awake, capable, and allowed —
or queues with a stated reason. Never on a sleeping laptop, never on
hardware that cannot do the work, never with silent access to the
controller's data.

## The three layers (pattern, original implementation)

1. **Network** — `NodeRegistry`: every node registers once and gets a
   stable private address label in 100.64.0.0/10, heartbeats keep its
   health (online / stale / offline / unknown), and routing only
   trusts nodes heard from recently. The registry persists as JSON
   (atomic write) and rejects duplicate ids, duplicate addresses and
   malformed state (a serialized `"false"` is never awake). Fresh heartbeats
   do not override an explicit sleeping state; invalid/future clocks are unknown.
2. **Orchestration** — `kevoroom/fleet.py`: declare machines (role, real/
   virtual, OS/arch, always-on, awake, capabilities, load), declare jobs,
   get a placement with human reasons plus a rejection reason per machine
   that was passed over.
3. **Workers** — distinct jobs per machine: CI and Windows/Linux VMs on
   the always-on Linux box; iOS/macOS builds and macOS VMs only on
   Apple-silicon hardware; overflow compute to whichever worker is freer.

## Rules encoded

- Sleeping machines get **zero jobs**, however capable.
- Workers beat the controller for placement: work survives the lid closing.
- Apple-platform kinds (`ios-build`, `macos-build`, `macos-vm`) require
  Apple-silicon hardware even if another machine claims the capability —
  arm64 macOS cannot be virtualised on Intel/Linux hosts.
- Access is asymmetric: controller → workers **full**; worker →
  controller **read-only + approval per read**; worker → worker **none**
  by default. A job that needs controller data is flagged
  `approval_required` at routing time, before anything runs.
- No eligible machine ⇒ **queued** with reasons, never misplaced.
- Batch routing counts placements toward load, so overflow spreads;
  routing is deterministic (same fleet + jobs ⇒ same placements).

## Check

`python -m unittest tests.test_fleet -v` (19 tests) — sleeping-controller,
VM/CI placement, Apple-silicon gate, approval flag + target-bound
receipts, queue-instead-of-misplace, load balancing + determinism,
access matrix, summary counts, duplicate/blank-id and malformed-state
rejection, registry addresses/health/idle/persistence, escaped board.

`render_board(machines, decisions)` returns a self-contained HTML fleet
board (machines, states, placements, access rule) for screenshot proof.

## Approval receipts

Routing flags `approval_required`; a worker reading the controller
additionally needs `issue_approval` — a receipt bound to that job,
worker, controller, read-only scope and an expiry of at most one hour
(default five minutes). `validate_approval` checks structure, identity
labels, and the half-open time interval [issued, expires). A valid
structure is not authenticated user approval or single-use enforcement:
a trusted runner must obtain actual user approval, bind it to the exact
read, and prevent replay before performing real reads. This module does
not supply that runner: UNVERIFIED on real machines.

## Honest limits vs a real mesh VPN (e.g. Tailscale)

This registry is the equivalent *journey* — named nodes, stable
private addresses, health, routing — with no account signup and no
install on any machine. It is not the same *thing*:

| Real mesh VPN | This registry |
| --- | --- |
| WireGuard tunnel, encrypted node-to-node | No tunnel, no encryption; address is a label |
| NAT traversal + relay fallback, reach from anywhere | Reachability is whatever transport already exists (SSH/relay) |
| MagicDNS names resolve to nodes | Names are registry ids only; nothing resolves them |
| Coordination server + key exchange | Local JSON file; no keys, no server |
| ACLs enforced in the data path | Access matrix + structural receipts are policy; enforcement needs a runner |

A real mesh VPN was previously blocked in this setup and is not
retried here. If the user later chooses one, registry ids/addresses
map 1:1 onto its node names/addresses and routing is unchanged.

## Rejected, permanently: subscription pooling

The source chain behind the intake video (original reel, summary-level
only — the reel itself was not opened) described pooling many paid AI
subscriptions through a proxy/load balancer. That stays rejected:
subscriptions are per-account, never pooled or shared, and no
capability kind for it exists (`subscription-pool` is refused as
unknown, covered by test). Idle capacity is borrowed only from our
own always-on machines (`idle_nodes`).

## Not in this slice

Actually dispatching to the chosen machine and live heartbeat senders
(runner layer), and any account/subscription pooling (above).

## Wired into the room (Dec 27)

`fleet_route` / `fleet_board` are owner-only room tools (same dispatch
as every other tool): declare machines + jobs, get placements with
reasons/rejections, summary, access matrix, idle always-on workers and
placed/queued counts, or the board HTML. Guests are refused; malformed
records, duplicate ids/addresses, a second controller and oversized
batches are refused. Placement only — no work is dispatched to a
machine, no tunnel is opened, and a flagged controller read still
needs its approval receipt before any runner acts. Live dispatch and
device judgement remain UNVERIFIED.

## Fleet Board (Dec 31): thread routing modes + manual last-seen

The board is now in the room UI (More → Fleet Board, lazy
`fleet-board.js`): the registry starts empty (every install starts
empty — sample machines load only on the explicit "Load sample"
tap, never preloaded), edit it (role, always-on, capabilities
VM/CI/mac, project checkouts, hand-typed `last_seen_minutes_ago`;
saved on that device only), declare one thread (project, kind,
access), and route it through the owner-only `fleet_route` tool.
The decision, reasons, passed-over machines and health labels
render from the server reply; nothing is dispatched.

- **Routing modes** — `normal`: best eligible (worker, always-on,
  least loaded). `prefer`: the named machine first when eligible,
  honest fallback with the reason named when it is not. `manual`:
  the pinned machine only; if it is asleep, stale, incapable or
  missing the project checkout, the thread queues — never a silent
  fallback.
- **Project match** — a thread naming a project only lands on a
  machine declaring that checkout (`projects`); capability and the
  Apple-silicon gate apply as before (Linux box: VM/CI; Apple
  silicon: macOS/iOS).
- **Access gate** — `read-only` threads run without a gate unless
  they must read the controller (read-only + approval per read, as
  before). `full` (write/run) always returns
  `status: awaiting-approval`; the panel's Approve tap records the
  owner's approval on that device only and says so — a real runner
  must still enforce it before any write/run. UNVERIFIED on device.
- **Manual last-seen** — heartbeat/last-seen here is typed by hand
  and labelled "manual entry — not a live heartbeat" in the API
  (`health`), the board HTML and the panel. Fresh ≤15 min counts
  online, ≤1 h stale, older offline, future unknown; anything but
  online gets zero jobs, like a sleeper. A manual `last_seen`
  without `now` is refused rather than guessed. A typed
  `last_seen_minutes_ago` is converted once, on Route, to an
  absolute `last_seen` timestamp that is written back and saved —
  routing again or reopening never refreshes it, so the entry
  goes stale/offline honestly.
- **Network pattern, not an install** — this adopts the bedroom-
  datacenter pattern (private network of named machines, threads
  routed to any machine/project, work on always-on workers) in
  original code. A real mesh VPN was previously blocked in this
  setup and is **not retried or installed** here; registry ids map
  onto such a network later if the owner chooses one. Free-tier
  shapes from the source lesson (small personal tailnet, a few
  free connect hosts) are context, not a dependency: this board
  needs no account and spends nothing.

Check: `python -m unittest tests.test_fleet_board -v` — prefer/
normal/manual, project match, full-vs-read-only gate, manual-health
bands, stale-manual zero jobs through dispatch, board + panel wiring.

## Balance weights, often-offline, power (Dec 31 deep mine)

Per-machine auto-routing weight, owner-declared in the registry:
`balance: prefer | normal | less-often | manual-only`. It shifts the
effective load (prefer −1, normal 0, less-often +2) so a less-often
box still takes overflow when the normal boxes are busy — a
preference, never a quota or a fixed share. `manual-only` is never
auto-picked in normal/prefer routing (passed over with the reason
named); an explicit manual pin still honours it. `often_offline: true`
(a lid-closes laptop) is used by auto routing only when no steadier
eligible machine exists, and the decision says so. These mirror the
load-balancing / often-offline semantics of remote agent-thread
orchestrators, in original code; nothing is installed or dispatched.

`watts` is the owner's declared draw per machine. The summary/board
estimate always-on energy as declared watts × 730 h/month, labelled
partial when any always-on machine declares no watts; no watts means
unknown, never an invented figure. Cost in money is not computed —
the rate is the owner's to apply.

Check: `python -m unittest tests.test_fleet_board -v` (balance,
manual-only, often-offline, power estimate + validation).
