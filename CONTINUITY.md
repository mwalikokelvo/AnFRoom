# Continuity + five-hole audit — AnF

Dec 31, 2026 video-study Room table, built in `anfroom/continuity.py`
and wired through dispatch (`summary_put`, `summary_resume`,
`chain_brief`, `chain_report`, `chain_list`, `link_check`,
`five_hole_audit`, `audit_receipts`, `log_review`).

- **Shared background summary+progress, one-click resume:** whoever is
  working writes summary/progress/done/half-done/failed-and-why/
  next-steps/files-first/open-questions per room or task
  (`summary_put`); any member resumes with one `summary_resume` call
  and gets the exact stored state plus a resume prompt that stops at
  open owner questions. Non-members are denied by id.
- **Manager brief/tag/report chain:** `chain_brief` tags a member
  worker with a report deadline; the next brief in a chain is refused
  until the previous report is posted, only the tagged worker can
  report, and an overdue link lists as `STALLED: report missing`.
- **Invite/link homograph guard:** `link_check` decodes punycode,
  flags mixed-script labels, non-ASCII hosts and userinfo tricks, and
  names the real host. Plain domains pass unwarned.
- **Five-hole audit, own deployment only:** `five_hole_audit`
  (owner-only) runs in-process fixtures — room/message IDOR, per-
  account login limit, old-admin route/tool inventory, upload
  allowlist by content (disguised executables refused in
  `anfroom/intake.py`), reset expiry (recovery session 1 hour,
  challenge 5 minutes) — reviews this room's audit log for prior
  probing, and stores a dated retest receipt (`audit_receipts`).
  Re-running is the retest: same attacks, receipt each time,
  "second try: nothing" only at 5/5.

Phone/device: UNVERIFIED. No other system is ever probed.
