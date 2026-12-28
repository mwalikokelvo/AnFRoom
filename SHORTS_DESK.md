# Shorts desk

Functioning slice (Dec 27, item 14 lane B): `kevoroom/shorts_desk.py`,
wired as room actions `shorts_check` and `shorts_verdict`.

- `check_script(spec)` computes spoken duration (~150 wpm), hook
  length, single-CTA count, caption/proof presence, fake-stat and
  slop-phrase flags; returns timed shot list + fixes + Markdown/JSON
  export. One problem, one feature, 15-45s target.
- `metrics_verdict(rows)` ranks posted Shorts by the Wilson lower
  bound of qualified rate (profile taps/signups/replies/meetings),
  never raw views; names the views-only trap and insufficient data.
- Manual, always: filming, posting, account work. Specs carrying
  post/publish/upload/schedule/price/token fields are rejected.
  Nothing here posts, sends, spends, or signs up.
- Lessons, original wording only: de-slop (one clear CTA, no
  fabricated stats, name the actual product), launch honesty, and
  Shorts-for-SaaS shape (hook, proof on screen, captions, one next
  step, qualified measurement). No creator code, text, or look copied.
