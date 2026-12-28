"use strict";
/* Code-group panels, lazy-loaded on first opening the Code group
   (same pattern as more.js): git Lanes (read-only repos, commits,
   file history/blame) and the Gate (queue, approvals, assists),
   moved verbatim out of app.js Dec 28 so the shell stays within
   205,000 raw / 55,000 gzipped without trimming features or
   raising caps. Not cold load, not SW-precached, accounted in
   tests/test_speed.py LAZY. Uses app.js globals ($, el, api,
   setStatus, load, lastDashboard) -- classic scripts share the
   global lexical scope, and this file only loads after app.js.
   Dashboard refresh reaches the renderers via globalThis after
   lazy load; before that the Code sections are hidden anyway. */

// -- git read-only side: Lanes, Board pin/snooze, Seats, Integrations --
function renderGitRepos(repos) {
  const box = $("git-repos"); box.replaceChildren();
  (repos || []).forEach((r) => {
    const b = el("button", r.name, "view-chip"); b.type = "button";
    b.setAttribute("aria-pressed", String(activeRepo === r.name));
    b.addEventListener("click", () => loadLanes(r.name));
    box.append(b);
  });
  if (!(repos || []).length)
    box.append(el("p", "No repos registered yet. Register one below (read-only).", "empty"));
  else if (!activeRepo) loadLanes(repos[0].name);
}
async function loadLanes(name) {
  const gen = generation;
  activeRepo = name;
  try {
    const ov = await api("git_overview", {name});
    if (gen !== generation) return;
    renderGitRepos(lastDashboard ? lastDashboard.git_repos : []);
    const box = $("lanes"); box.replaceChildren();
    box.append(el("p", ov.repo + " \u00b7 branch " + (ov.branch || "(detached)") +
      " \u00b7 HEAD " + ov.head + " \u00b7 WIP " + ov.wip_count +
      " file(s) \u00b7 checked " + new Date(ov.checked_at * 1000).toLocaleTimeString() +
      " \u00b7 read-only", "meta"));
    if (ov.wip_count) {
      box.append(el("p", "WIP staged: " + (ov.wip.staged.join(", ") || "—") +
        " \u00b7 unstaged: " + (ov.wip.unstaged.join(", ") || "—") +
        " \u00b7 untracked: " + (ov.wip.untracked.join(", ") || "—"), "meta"));
    }
    const graph = el("div", "", "lane-graph");
    ov.commits.forEach((c) => {
      const row = el("button", "", "lane-row"); row.type = "button";
      const dots = el("span", "", "lane-dots");
      for (let i = 0; i < Math.max(1, c.lane_count); i++) {
        dots.append(el("span", i === c.lane ? "\u25cf" : "\u2502",
                       i === c.lane ? "lane-dot-on" : "lane-dot-off"));
      }
      row.append(dots, el("span",
        c.short + " " + c.subject +
        (c.refs.length ? "  [" + c.refs.join(", ") + "]" : "") +
        " \u00b7 " + c.author + " \u00b7 " + relativeTime(c.at) + " ago"));
      row.addEventListener("click", () => loadCommit(ov.repo, c.sha));
      graph.append(row);
    });
    box.append(graph);
    const branches = el("div");
    branches.append(el("h3", "Branches"));
    ov.branches.forEach((b) => {
      branches.append(el("p", (b.current ? "* " : "") + b.name + " " + b.sha +
        (b.upstream ? " \u2192 " + b.upstream + " (+" + b.ahead + "/-" + b.behind + ")" : "") +
        (b.is_main ? " \u00b7 main locked" : "") +
        (b.never_merge ? " \u00b7 NEVER MERGE" : "") +
        " \u00b7 " + b.subject, "meta"));
    });
    box.append(branches);
    box.append(el("h3", "Worktrees / seats on disk"));
    if (!ov.worktrees.length) box.append(el("p", "No worktrees.", "empty"));
    ov.worktrees.forEach((w) => box.append(el("p",
      (w.branch || "(detached)") + " \u00b7 " + (w.head || "") + " \u00b7 " + w.path, "meta")));
    box.append(el("h3", "Stashes"));
    if (!ov.stashes.length) box.append(el("p", "No stashes.", "empty"));
    ov.stashes.forEach((st) => box.append(el("p", st.subject, "meta")));
    if (ov.tags.length)
      box.append(el("p", "Tags: " + ov.tags.join(", "), "meta"));
  } catch (e) { if (gen === generation) setStatus(e.message); }
}
async function loadCommit(repo, sha) {
  const gen = generation;
  try {
    const c = await api("git_commit", {name: repo, sha});
    if (gen !== generation) return;
    const box = $("commit-detail"); box.replaceChildren();
    box.append(el("h3", c.subject));
    box.append(el("p", c.sha + " \u00b7 " + c.author + " \u00b7 " +
      new Date(c.at * 1000).toLocaleString(), "meta"));
    if (c.body) box.append(el("p", c.body, "meta"));
    box.append(el("p", "Files: " +
      c.files.map((f) => f.status + " " + f.path).join(", "), "meta"));
    const pre = el("pre", c.diff.slice(0, 20000), "diff-view");
    box.append(pre);
    if (c.diff_truncated) box.append(el("p", "Diff truncated.", "meta"));
    scrollToId("commit-detail");
  } catch (e) { if (gen === generation) setStatus(e.message); }
}
$("repo-register").addEventListener("click", async () => {
  try {
    const never = $("repo-never").value.split(",").map((x) => x.trim()).filter(Boolean);
    const out = await api("git_register_repo", {
      name: $("repo-name").value.trim(), path: $("repo-path").value.trim(),
      github: $("repo-github").value.trim(), never_merge: never});
    setStatus("Registered read-only repo: " + out.name + ".");
    activeRepo = out.name;
    await load();
  } catch (e) { setStatus(e.message); }
});
async function fileStory(kind) {
  if (!activeRepo) { setStatus("Register/select a repo first."); return; }
  const path = $("file-path").value.trim();
  if (!path) { fieldError($("file-path"), "Enter a repo-relative file path."); return; }
  try {
    const box = $("file-story"); box.replaceChildren();
    if (kind === "history") {
      const out = await api("git_file_history", {name: activeRepo, path});
      box.append(el("h3", "History: " + out.path));
      if (!out.history.length) box.append(el("p", "No history found.", "empty"));
      out.history.forEach((h) => box.append(el("p",
        h.short + " " + h.subject + " \u00b7 " + h.author + " \u00b7 " +
        new Date(h.at * 1000).toLocaleDateString(), "meta")));
    } else {
      const out = await api("git_blame", {name: activeRepo, path});
      box.append(el("h3", "Blame: " + out.path));
      const pre = el("pre", out.lines.map((l) =>
        l.line + " " + l.sha + " " + (l.author || "") + "  " + l.text).join("\n"),
        "diff-view");
      box.append(pre);
      if (out.truncated) box.append(el("p", "Blame truncated.", "meta"));
    }
  } catch (e) { setStatus(e.message); }
}
$("file-history").addEventListener("click", () => fileStory("history"));
$("file-blame").addEventListener("click", () => fileStory("blame"));
// -- the Gate: queue, approvals, assists (proposals only) --
function gateCard(p) {
  const c = el("article", "", "card work-card");
  c.append(el("h3", p.kind + " " + p.branch + " \u2192 " + p.target_branch +
    " \u2014 " + p.status));
  c.append(el("p", [p.repo, p.pr_ref, "checks " + p.checks_state,
    "review " + p.review_state,
    p.reviewer ? "reviewer " + p.reviewer : "",
    p.author ? "author " + p.author : "", p.profile,
    p.result ? "result: " + p.result : ""].filter(Boolean).join(" \u00b7 "), "meta"));
  if (p.evidence_url) c.append(el("p", "Evidence: " + p.evidence_url, "meta evidence"));
  if (p.status === "proposed") {
    const row = el("div", "", "row");
    const yes = el("button", p.kind === "merge" ? "Approve into Gate queue" : "Approve");
    yes.type = "button";
    yes.addEventListener("click", async () => {
      if (!confirm("Approve Gate " + p.kind + " " + p.branch + "?")) return;
      try {
        const out = await api("gate_approve", {proposal_id: p.id, approve: true});
        setStatus("Gate: " + out.status + ".");
        await load();
      } catch (e) { setStatus(e.message); }
    });
    const no = el("button", "Reject", "secondary"); no.type = "button";
    no.addEventListener("click", async () => {
      try {
        await api("gate_approve", {proposal_id: p.id, approve: false});
        await load();
      } catch (e) { setStatus(e.message); }
    });
    row.append(yes, no); c.append(row);
  }
  return c;
}
function renderGate(gate) {
  const box = $("gate"); box.replaceChildren();
  if (!gate) { box.append(el("p", "Gate loads after sign-in.", "empty")); return; }
  box.append(el("p", "Queued merges: " + gate.queued.length +
    " \u00b7 executing: " + gate.executing.length +
    " \u00b7 approved actions: " + gate.approved.length +
    " \u00b7 proposed: " + gate.proposed.length +
    " \u00b7 one merge at a time \u00b7 force-push: never", "meta"));
  const all = [...gate.executing, ...gate.queued, ...gate.approved, ...gate.proposed];
  if (!all.length) box.append(el("p", "Gate queue is empty.", "empty"));
  all.forEach((p) => box.append(gateCard(p)));
}
$("gate-create").addEventListener("click", async () => {
  const kind = $("gate-kind").value;
  const raw = $("gate-payload").value.trim();
  const payload = {};
  if (kind === "cherry_pick")
    payload.commits = raw.split(/[,\s]+/).filter(Boolean);
  else if (kind === "partial_stash")
    payload.files = raw.split(/[,\n]+/).map((x) => x.trim()).filter(Boolean);
  else if (kind === "conflict_resolve") payload.patch = raw;
  else if (kind === "stash") payload.message = raw || "kevo-room stash";
  try {
    await api("gate_create_proposal", {
      kind, repo: $("gate-repo").value.trim(),
      branch: $("gate-branch").value.trim(),
      target_branch: $("gate-target").value.trim() || "main",
      pr_ref: $("gate-pr").value.trim(),
      author: $("gate-author").value.trim(), payload});
    setStatus("Gate proposal created; it needs evidence + your approval.");
    await load();
  } catch (e) { setStatus(e.message); }
});
function renderAssists(assists) {
  const box = $("assists"); box.replaceChildren();
  if (!assists || !assists.length) {
    box.append(el("p", "No assist requests.", "empty"));
    return;
  }
  assists.forEach((a) => {
    const c = el("article", "", "card");
    c.append(el("h3", a.kind + " \u2014 " + a.status));
    c.append(el("p", a.context.slice(0, 300), "meta"));
    if (a.response) c.append(el("p", "Proposal: " + a.response.slice(0, 1000)));
    if (a.status === "answered") {
      const row = el("div", "", "row");
      const yes = el("button", "Accept (does not apply)"); yes.type = "button";
      yes.addEventListener("click", async () => {
        try {
          const out = await api("assist_decide", {assist_id: a.id, accept: true});
          setStatus(out.next_step);
          await load(true);
        } catch (e) { setStatus(e.message); }
      });
      const no = el("button", "Reject", "secondary"); no.type = "button";
      no.addEventListener("click", async () => {
        try {
          await api("assist_decide", {assist_id: a.id, accept: false});
          await load(true);
        } catch (e) { setStatus(e.message); }
      });
      row.append(yes, no); c.append(row);
    }
    box.append(c);
  });
}
$("assist-create").addEventListener("click", async () => {
  try {
    await api("assist_create", {kind: $("assist-kind").value,
      context: $("assist-context").value.trim(), repo: activeRepo || ""});
    setStatus("Assist requested; a partner answers with a proposal.");
    await load(true);
  } catch (e) { setStatus(e.message); }
});


globalThis.renderGitRepos = renderGitRepos;
globalThis.renderGate = renderGate;
globalThis.renderAssists = renderAssists;
