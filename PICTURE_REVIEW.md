# Comment on the picture — review board

Collapsed labelled section in the More group. Original code,
patterns only from a public study of variant-review workflows.

- Add render/version entries with factor tags (opening, size,
  length; extra factor names allowed).
- Leave a note on one or more picked versions. The note scope is
  computed as the factor intersection across the versions it
  applies to: only shared name=value pairs stay in scope, and the
  board derives every version matching that scope. Versions
  sharing no factor give an exact-versions-only scope, labelled.
- Answer a note with before/after text. Answering records only;
  it never approves, shares, posts or deletes.
- Approve, share, post and delete are human-only. An agent actor
  attempting one gets a blocked receipt (recorded and shown,
  nothing performed); a human performs it and gets a performed
  receipt. The registered agent kind decides.
- Export the review (versions, notes, receipts) as JSON.
- Stored locally in the room database. Device UNVERIFIED.

— AnF
