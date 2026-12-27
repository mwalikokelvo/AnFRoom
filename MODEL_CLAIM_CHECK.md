# Model-claim check

Before downloading a model or repeating a reel claim, run the claim
against the model card. `kevoroom/model_claim_check.py` decides, from
supplied facts only:

- **Fit**: total parameters decide memory, active parameters decide
  speed. A 30B MoE activating 3B still needs room for all 30B, plus
  KV-cache/runtime headroom, minus an OS reserve. Verdicts:
  `fits` / `tight` (incl. partial CPU offload) / `no-fit` /
  `not-a-model` (a harness with no weights) /
  `unverified` (missing or invalid fit inputs).
- **Claims**: `runs-on-laptop` vs the fit verdict; `beats` only with
  a named shared benchmark with two finite numeric scores
  (higher wins by default, or explicitly lower wins); a plausible memory
  fit is not a demonstrated laptop run; `open-source` vs the
  actual licence (Apache/MIT vs OpenMDW-1.1 vs weights-only vs
  unknown -- unknown never passes); `local-model` refused for
  harnesses; vendor-reported benchmarks labelled as such.
- **Catalog**: Nemotron-Labs Cascade-3-30B-A3B (open weights,
  OpenMDW-1.1, ~63 GB BF16 -- server GPU, not a laptop), NVIDIA NOCA
  (Apache-2.0 computer-use harness, no weights; headline OSWorld
  score earned with a closed model), and the house 4B gate model.

Origin: Dec 27 2026 Jensen/open-models video study (spine
`studies/jensen-open-models-20261227/`). The releases are real; the
reel's "runs on a laptop and beats Opus 5" and "two local models"
framing is not. Nothing here downloads or runs a model; device proof
stays UNVERIFIED until a model runs on the target machine.
