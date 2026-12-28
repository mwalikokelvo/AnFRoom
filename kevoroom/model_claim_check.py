"""Model-claim check: does the reel claim survive the model card?

Original contract from the Dec 27 2026 Jensen/open-models video study.
The video claimed two free local models, one that "runs on a laptop
and beats Opus 5" and an open computer-use model. Primary sources say:
Nemotron-Labs Cascade-3-30B-A3B is open weights (OpenMDW-1.1) whose
BF16 checkpoint is ~63 GB -- a server-GPU model, not a laptop one --
and NVIDIA NOCA is an Apache-2.0 computer-use *harness* with no
weights at all, whose headline OSWorld score was earned by a closed
model. Neither fact makes the releases bad; both make the reel wrong.

This module is the reusable lesson, as code a caller can run before
downloading anything or repeating a claim:

- ``weights_gb`` / ``fit_verdict``: total parameters decide memory,
  active parameters decide speed. A 30B MoE activating 3B still needs
  room for all 30B.
- ``claim_audit``: checks the four hype shapes -- laptop claim vs
  weights, "beats X" without a shared benchmark, "open source" vs the
  actual licence, "local model" for a harness that ships no weights --
  and labels vendor-reported benchmarks as vendor-reported.
- ``CATALOG``: the two releases from the video plus the house gate
  model, with sourced facts, so the check runs on real entries.
- ``receipt``: a plain-text verdict a person can read in one screen.

Deterministic and offline: callers supply facts, this module decides.
Unknown is never a pass. Nothing here downloads, installs or runs a
model; a fit verdict is arithmetic, not a device proof (UNVERIFIED
until the model actually runs on the target machine).
"""

__all__ = [
    "weights_gb", "fit_verdict", "claim_audit", "receipt", "CATALOG",
    "LICENCE_KINDS",
]

# Licence kinds, weakest-to-strongest openness for our purposes. The
# point is naming, not legal advice: read the licence before shipping.
LICENCE_KINDS = {
    "apache-2.0": "open source code licence",
    "mit": "open source code licence",
    "openmdw-1.1": "open model licence (permissive; notices on "
                   "redistribution; not Apache/MIT)",
    "vendor-open-model": "vendor open-model licence (read the terms)",
    "weights-only": "weights downloadable, licence restricts use",
    "closed": "no weights, no source",
    "unknown": "licence not stated -- unknown is never a pass",
}

_BITS = {"bf16": 16, "fp16": 16, "fp8": 8, "int8": 8, "q8": 8,
         "q6": 6, "q5": 5, "q4": 4, "q3": 3, "q2": 2}


def weights_gb(total_params_b, quant="bf16"):
    """Checkpoint size in GB. Total params, never active params."""
    if not isinstance(total_params_b, (int, float)) or total_params_b <= 0:
        raise ValueError("total_params_b must be a positive number")
    key = str(quant).lower()
    if key not in _BITS:
        raise ValueError(f"unknown quant {quant!r}; known: {sorted(_BITS)}")
    return round(total_params_b * _BITS[key] / 8, 1)


def fit_verdict(model, machine):
    """Can this model live on this machine? Arithmetic, honestly labelled.

    model:   {name, total_params_b, active_params_b?, quant?,
              weights_gb? (overrides arithmetic), kind?}
    machine: {name, ram_gb, vram_gb? (0/None = integrated/shared),
              reserve_gb? (OS + apps headroom, default 2)}
    Returns {verdict: fits|tight|no-fit|not-a-model, weights_gb,
             usable_gb, reasons[]}.
    """
    if model.get("kind") == "harness":
        return {"verdict": "not-a-model", "weights_gb": 0.0,
                "usable_gb": None,
                "reasons": ["ships no weights; fit depends on whichever "
                            "model it is pointed at"]}
    size = model.get("weights_gb")
    if size is None:
        size = weights_gb(model["total_params_b"],
                          model.get("quant", "bf16"))
    ram = float(machine["ram_gb"])
    vram = machine.get("vram_gb") or 0
    reserve = float(machine.get("reserve_gb", 2))
    # Dedicated VRAM holds weights; shared/integrated draws on RAM.
    usable = round(vram if vram else ram - reserve, 1)
    reasons = []
    active = model.get("active_params_b")
    if active and active < model["total_params_b"]:
        reasons.append(
            f"MoE: {active}B active per token decides speed, "
            f"{model['total_params_b']}B total decides memory")
    # KV cache + runtime overhead: require 15% headroom over weights.
    needed = round(size * 1.15, 1)
    if needed <= usable:
        verdict = "fits"
        reasons.append(f"weights {size} GB + overhead {needed} GB "
                       f"<= usable {usable} GB")
    elif vram and size <= ram - reserve:
        verdict = "tight"
        reasons.append(f"weights {size} GB exceed VRAM {vram} GB; "
                       f"partial CPU offload from {ram} GB RAM is "
                       f"possible but slow -- not a native fit")
    elif size <= usable:
        verdict = "tight"
        reasons.append(f"weights {size} GB fit usable {usable} GB but "
                       f"leave no room for KV cache/runtime overhead")
    else:
        verdict = "no-fit"
        reasons.append(f"weights {size} GB > usable {usable} GB on "
                       f"{machine.get('name', 'this machine')}")
    return {"verdict": verdict, "weights_gb": size,
            "usable_gb": usable, "reasons": reasons}


def claim_audit(model, claims, machine=None):
    """Check reel-style claims against supplied primary-source facts.

    claims: list of dicts, each {kind, text, evidence?} where kind is
    one of runs-on-laptop | beats | open-source | local-model |
    benchmark. Returns a list of {claim, verdict, why} with verdict
    supported | overstated | false | unverified.
    """
    out = []
    for claim in claims:
        kind, text = claim.get("kind"), claim.get("text", "")
        evidence = claim.get("evidence")
        if kind == "runs-on-laptop":
            if machine is None:
                verdict, why = "unverified", "no machine specified"
            else:
                fit = fit_verdict(model, machine)
                if fit["verdict"] == "fits":
                    verdict, why = "supported", "; ".join(fit["reasons"])
                elif fit["verdict"] == "tight":
                    verdict = "overstated"
                    why = "; ".join(fit["reasons"])
                else:
                    verdict = "false"
                    why = "; ".join(fit["reasons"])
        elif kind == "beats":
            if evidence and evidence.get("shared_benchmark"):
                score, rival = evidence.get("score"), evidence.get("rival_score")
                if score is not None and rival is not None and score <= rival:
                    verdict = "false"
                    why = (f"shared benchmark "
                           f"{evidence['shared_benchmark']}: {score} does "
                           f"not beat {rival}")
                    out.append({"claim": text, "kind": kind,
                                "verdict": verdict, "why": why})
                    continue
                verdict = "supported"
                why = (f"shared benchmark {evidence['shared_benchmark']}: "
                       f"{evidence.get('score')} vs "
                       f"{evidence.get('rival_score')}"
                       + (" (vendor-reported)"
                          if evidence.get("vendor_reported") else ""))
            else:
                verdict = "unverified"
                why = ("no shared-benchmark evidence supplied; a peer "
                       "table without the named rival proves nothing")
        elif kind == "open-source":
            licence = str(model.get("licence", "unknown")).lower()
            label = LICENCE_KINDS.get(licence, LICENCE_KINDS["unknown"])
            if licence in ("apache-2.0", "mit"):
                verdict, why = "supported", label
            elif licence in ("openmdw-1.1", "vendor-open-model"):
                verdict = "overstated"
                why = f"open weights under {label}; say that, not " \
                      f"'open source' unqualified"
            elif licence == "unknown":
                verdict, why = "unverified", label
            else:
                verdict, why = "false", label
        elif kind == "local-model":
            if model.get("kind") == "harness":
                verdict = "false"
                why = ("a harness with no weights; it runs wherever its "
                       "configured model runs, local or hosted")
            elif model.get("weights_gb") or model.get("total_params_b"):
                verdict = "supported"
                why = "weights are downloadable and runnable locally, " \
                      "hardware permitting (see fit verdict)"
            else:
                verdict, why = "unverified", "no weights facts supplied"
        elif kind == "benchmark":
            if evidence and evidence.get("vendor_reported"):
                verdict = "overstated"
                why = "score is vendor-reported; independent result " \
                      "UNVERIFIED until reproduced"
            elif evidence:
                verdict, why = "supported", "independent evidence supplied"
            else:
                verdict, why = "unverified", "no evidence supplied"
        else:
            verdict, why = "unverified", f"unknown claim kind {kind!r}"
        out.append({"claim": text, "kind": kind,
                    "verdict": verdict, "why": why})
    return out


# Sourced facts, Dec 27 2026 study. Benchmarks are vendor-reported.
CATALOG = {
    "cascade-3-30b-a3b": {
        "name": "Nemotron-Labs Cascade-3-30B-A3B",
        "kind": "model", "total_params_b": 31.58, "active_params_b": 3,
        "quant": "bf16", "weights_gb": 63.2, "licence": "openmdw-1.1",
        "released": "2026-12-18",
        "facts": "30B MoE / 3B active, 1M context, SWE-bench Verified "
                 "75.7 and Terminal-Bench 2.1 85.3 (NVIDIA-reported); "
                 "documented route is vLLM on Hopper/Blackwell; no "
                 "official GGUF/Ollama build at study time",
    },
    "noca": {
        "name": "NVIDIA NOCA (Open Computer Agent)",
        "kind": "harness", "licence": "apache-2.0",
        "released": "2026-12-16",
        "facts": "computer-use harness (Go CLI + Python, OpenShell "
                 "sandbox, keys never enter the sandbox); ships no "
                 "weights; OSWorld 1.0 88.1% was earned with a closed "
                 "model, open-model presets are compatibility, not "
                 "proven ability",
    },
    "qwen3.5-4b": {
        "name": "Qwen3.5-4B (house gate model)",
        "kind": "model", "total_params_b": 4, "active_params_b": 4,
        "quant": "q4", "licence": "unknown",
        "facts": "always-on gate model sized for an 8 GB machine; "
                 "licence to be re-read from its card before any "
                 "redistribution claim",
    },
}

LAPTOP_8GB = {"name": "8.3 GB integrated-graphics laptop",
              "ram_gb": 8.3, "vram_gb": 0, "reserve_gb": 2}


def receipt(model, claims, machine=LAPTOP_8GB):
    """One-screen plain-text verdict: fit first, then each claim."""
    fit = fit_verdict(model, machine)
    lines = [f"{model['name']} on {machine['name']}: {fit['verdict']}"]
    lines += [f"  - {r}" for r in fit["reasons"]]
    for row in claim_audit(model, claims, machine):
        lines.append(f"[{row['verdict']}] {row['claim']} -- {row['why']}")
    lines.append("Device proof: UNVERIFIED until run on the machine.")
    return "\n".join(lines)
