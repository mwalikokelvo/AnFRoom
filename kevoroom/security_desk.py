"""Security scan desk: original static scan of a local repo (Dec 27).

Lesson adopted from studying autonomous pentest tools, in our own
code and at our scale: findings must carry evidence and a receipt,
and the verdict must say what was actually checked. This desk does
STATIC analysis only -- it reads files, never executes the target,
never touches the network, and is NOT a penetration test. It does
not prove an app is safe; it catches cheap, concrete hygiene holes
before a human or a real pentest looks:

- dependency manifests/lockfiles: deps listed, unpinned flagged
- secret-shaped strings: reported redacted, values never echoed
- Content-Security-Policy in HTML: presence and obvious weakness
- tracker gate: third-party analytics/ads/error hosts present in
  shipped HTML/JS (consent gating cannot be proven statically, so
  presence is the finding and the receipt says so)

Stdlib only. Owner-only through dispatch: scanning a path reads the
local filesystem, so partner tokens do not get this tool.
"""
import json
import os
import re
import sys
from pathlib import Path

LABEL = ("Static scan only — not a penetration test. Files were read, "
         "nothing was executed, no network was touched. A clean "
         "receipt is not proof of safety.")
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv",
             ".tox", ".mypy_cache", ".pytest_cache", "vendor"}
TEXT_SUFFIXES = {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx",
                 ".html", ".htm", ".json", ".toml", ".txt", ".md",
                 ".yml", ".yaml", ".cfg", ".ini", ".sh", ".env",
                 ".xml", ".gradle", ".properties", ".lock", ""}
MAX_FILE_BYTES = 512_000
MAX_FILES = 4000
# /private/etc: on macOS /etc is a symlink there, so resolve() lands
# outside "/etc" and the refusal below never fired (macOS CI, #181).
DENY_ROOTS = ("/etc", "/private/etc", "/proc", "/sys", "/dev", "/boot")

MANIFESTS = {"package.json", "requirements.txt", "pyproject.toml",
             "Pipfile", "Gemfile", "go.mod", "Cargo.toml",
             "composer.json", "build.gradle", "pom.xml"}
LOCKFILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml",
             "poetry.lock", "uv.lock", "Pipfile.lock", "Gemfile.lock",
             "Cargo.lock", "composer.lock", "go.sum"}
# manifest -> acceptable lockfiles (empty = no lockfile convention)
LOCK_FOR = {
    "package.json": {"package-lock.json", "yarn.lock", "pnpm-lock.yaml"},
    "pyproject.toml": {"poetry.lock", "uv.lock"},
    "Pipfile": {"Pipfile.lock"}, "Gemfile": {"Gemfile.lock"},
    "Cargo.toml": {"Cargo.lock"}, "composer.json": {"composer.lock"},
    "go.mod": {"go.sum"},
}

TRACKERS = (
    ("google-tag-manager", r"googletagmanager\.com|gtag\s*\("),
    ("google-analytics", r"google-analytics\.com|analytics\.js|ga\s*\(\s*['\"]create"),
    ("meta-pixel", r"connect\.facebook\.net|fbevents\.js|fbq\s*\("),
    ("hotjar", r"static\.hotjar\.com|hotjar\.com/c"),
    ("posthog", r"posthog\.com|posthog-js|i\.posthog"),
    ("sentry", r"browser\.sentry-cdn\.com|@sentry/|sentry\.io/"),
    ("mixpanel", r"cdn\.mxpnl\.com|mixpanel\.com/lib|mixpanel\.init"),
    ("segment", r"cdn\.segment\.com|analytics\.load\s*\("),
    ("microsoft-clarity", r"clarity\.ms/tag"),
    ("intercom", r"widget\.intercom\.io|intercomcdn"),
    ("fullstory", r"fullstory\.com/s/fs\.js|edge\.fullstory\.com"),
    ("heap", r"cdn\.heapanalytics\.com"),
    ("plausible", r"plausible\.io/js"),
    ("amplitude", r"cdn\.amplitude\.com|amplitude\.getInstance"),
)
_TRACKER_RES = [(name, re.compile(pat, re.I)) for name, pat in TRACKERS]

_SECRET_RES = (
    ("private-key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----")),
    ("aws-access-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b|\bgithub_pat_[A-Za-z0-9_]{30,}\b")),
    ("openai-style-key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{24,}\b")),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
    ("generic-assignment", re.compile(
        r"(?i)\b(?:api[_-]?key|secret|password|passwd|auth[_-]?token|"
        r"access[_-]?token|private[_-]?key)\b\s*[:=]\s*['\"]([^'\"]{8,})['\"]")),
)
_PLACEHOLDER = re.compile(
    r"(?i)example|changeme|placeholder|your[-_]|xxxx|\*\*\*|"
    r"process\.env|os\.environ|getenv|\$\{|<[^>]+>|redacted|dummy|"
    r"sample|test[-_]?only|fake|synthetic|not[-_]?a[-_]?real")


def _finding(severity, kind, path, detail, line=None):
    return {"severity": severity, "kind": kind, "path": path,
            "line": line, "detail": detail}


def _is_unpinned(spec):
    s = str(spec).strip()
    if not s or s in ("*", "latest"):
        return True
    if re.match(r"(?i)^(git\+|https?://|file:)", s):
        return True
    # exact version only counts as pinned
    return not re.fullmatch(r"=?=?\s*v?\d+(?:\.\d+){1,3}(?:[-+][\w.]+)?", s)


def _deps_from_manifest(name, text):
    """(deps, parse_error) -- deps is [(name, spec, unpinned)]."""
    deps = []
    try:
        if name == "package.json" or name == "composer.json":
            data = json.loads(text)
            for section in ("dependencies", "devDependencies", "require",
                            "require-dev"):
                for dep, spec in (data.get(section) or {}).items():
                    if dep == "php":
                        continue
                    deps.append((dep, str(spec), _is_unpinned(spec)))
        elif name.startswith("requirements"):
            for raw in text.splitlines():
                line = raw.split("#")[0].strip()
                if not line or line.startswith("-"):
                    continue
                m = re.match(r"([A-Za-z0-9_.-]+)\s*(.*)$", line)
                if m:
                    spec = m.group(2).strip()
                    deps.append((m.group(1), spec or "(none)",
                                 not spec.startswith("==")))
        elif name == "pyproject.toml":
            for m in re.finditer(r'"([A-Za-z0-9_.-]+)\s*([^"]*)"', text):
                dep, spec = m.group(1), m.group(2).strip()
                if dep.lower() in ("python",) or not re.search(
                        r"[<>=~!]", spec):
                    continue
                deps.append((dep, spec, not spec.startswith("==")))
        elif name == "go.mod":
            for m in re.finditer(r"(?m)^\s*([\w./-]+)\s+(v[\w.+-]+)", text):
                if m.group(1) not in ("module", "go"):
                    deps.append((m.group(1), m.group(2), False))
        elif name == "Cargo.toml":
            in_deps = False
            for raw in text.splitlines():
                if raw.strip().startswith("["):
                    in_deps = "dependencies" in raw
                    continue
                m = re.match(r'\s*([\w-]+)\s*=\s*"?([^"\n{]+)"?', raw)
                if in_deps and m:
                    spec = m.group(2).strip().strip('"')
                    deps.append((m.group(1), spec, _is_unpinned(spec)))
        elif name == "Gemfile":
            for m in re.finditer(r"gem\s+['\"]([\w-]+)['\"](?:\s*,\s*['\"]([^'\"]+)['\"])?", text):
                spec = m.group(2) or "(none)"
                deps.append((m.group(1), spec, _is_unpinned(spec)
                             if m.group(2) else True))
    except (ValueError, AttributeError) as exc:
        return deps, f"unparseable manifest: {type(exc).__name__}"
    return deps, None


def _csp_findings(rel, text):
    policy = None
    for tag in re.findall(r"<meta\b[^>]*>", text, re.I):
        if not re.search(r"http-equiv\s*=\s*['\"]Content-Security-Policy"
                         r"['\"]", tag, re.I):
            continue
        m = re.search(r'content\s*=\s*"([^"]*)"', tag, re.I) or \
            re.search(r"content\s*=\s*'([^']*)'", tag, re.I)
        if m:
            policy = m.group(1)
            break
    if policy is None:
        return [_finding("medium", "csp-missing", rel,
                         "no Content-Security-Policy meta tag; a "
                         "server header would not be visible to a "
                         "static scan — verify at serve time")]
    policy = policy.lower()
    out = []
    for token, why in (("'unsafe-inline'", "allows inline script/style"),
                       ("'unsafe-eval'", "allows eval()"),
                       ("*", "wildcard source")):
        if token == "*":
            if re.search(r"(?:default-src|script-src)[^;]*\s\*(?:\s|;|$)",
                         policy):
                out.append(_finding("medium", "csp-weak", rel,
                                    "wildcard source in CSP"))
        elif token in policy:
            out.append(_finding("medium", "csp-weak", rel,
                                f"CSP contains {token} ({why})"))
    if "default-src" not in policy and "script-src" not in policy:
        out.append(_finding("low", "csp-weak", rel,
                            "CSP sets neither default-src nor script-src"))
    return out


def scan_repo(path, max_files=MAX_FILES):
    """Static-scan a local directory. Returns the receipt dict."""
    if not isinstance(path, str) or not path.strip():
        raise ValueError("path required")
    root = Path(path).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"not a directory: {path}")
    if str(root) in ("/",) or any(
            str(root) == d or str(root).startswith(d + "/")
            for d in DENY_ROOTS):
        raise ValueError("refusing to scan a system directory")
    if root.name == ".ssh" or ".ssh" in root.parts:
        raise ValueError("refusing to scan a credential directory")
    if not isinstance(max_files, int) or isinstance(max_files, bool) \
            or max_files < 1:
        raise ValueError("max_files must be a positive int")

    findings, manifests, lockfiles, dependencies = [], [], [], []
    scanned = skipped = truncated = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames
                             if d not in SKIP_DIRS
                             and not Path(dirpath, d).is_symlink())
        for fname in sorted(filenames):
            fpath = Path(dirpath, fname)
            rel = str(fpath.relative_to(root))
            if fpath.is_symlink():
                skipped += 1
                continue
            if fname == ".env" or (fname.startswith(".env.")
                                   and fname != ".env.example"):
                findings.append(_finding(
                    "high", "env-file", rel,
                    "environment file in the tree; secrets belong "
                    "outside the repo (contents not read into receipt)"))
            is_manifest = fname in MANIFESTS or (
                fname.startswith("requirements") and fname.endswith(".txt"))
            if fname in LOCKFILES:
                lockfiles.append(rel)
            if fpath.suffix.lower() not in TEXT_SUFFIXES \
                    and fname not in MANIFESTS | LOCKFILES:
                skipped += 1
                continue
            if scanned >= max_files:
                truncated += 1
                continue
            try:
                if fpath.stat().st_size > MAX_FILE_BYTES:
                    skipped += 1
                    continue
                text = fpath.read_text(encoding="utf-8", errors="strict")
            except (OSError, UnicodeDecodeError):
                skipped += 1
                continue
            scanned += 1
            if is_manifest:
                manifests.append(rel)
                deps, err = _deps_from_manifest(fname, text)
                if err:
                    findings.append(_finding("low", "manifest-parse",
                                             rel, err))
                for dep, spec, unpinned in deps:
                    dependencies.append({"manifest": rel, "name": dep,
                                         "spec": spec,
                                         "unpinned": unpinned})
                    if unpinned:
                        findings.append(_finding(
                            "low", "unpinned-dependency", rel,
                            f"{dep} spec {spec!r} is not an exact pin"))
            # secrets: report kind/place only, never the value
            for lineno, line in enumerate(text.splitlines(), 1):
                for kind, rx in _SECRET_RES:
                    m = rx.search(line)
                    if not m:
                        continue
                    value = m.group(1) if m.groups() else m.group(0)
                    if _PLACEHOLDER.search(value) and \
                            kind == "generic-assignment":
                        continue
                    findings.append(_finding(
                        "high", "secret-shaped", rel,
                        f"{kind} string present (value redacted, "
                        f"{len(value)} chars); rotate it if real, "
                        f"remove from history", line=lineno))
                    break
            if fpath.suffix.lower() in (".html", ".htm"):
                findings.extend(_csp_findings(rel, text))
            if fpath.suffix.lower() in (".html", ".htm", ".js", ".mjs",
                                        ".ts", ".tsx", ".jsx"):
                for tname, rx in _TRACKER_RES:
                    if rx.search(text):
                        findings.append(_finding(
                            "medium", "tracker-present", rel,
                            f"{tname} code/host present in shipped "
                            f"files; consent gating cannot be proven "
                            f"statically — treat as pre-consent until "
                            f"shown otherwise"))
    lock_names = {Path(p).name for p in lockfiles}
    for rel in manifests:
        wanted = LOCK_FOR.get(Path(rel).name)
        if wanted and not (wanted & lock_names):
            findings.append(_finding(
                "medium", "lockfile-missing", rel,
                f"no lockfile ({'/'.join(sorted(wanted))}) beside "
                f"this manifest; installs are not reproducible"))
    if truncated:
        findings.append(_finding(
            "medium", "scan-truncated", ".",
            f"{truncated} file(s) beyond max_files={max_files} were "
            f"not scanned; receipt is partial"))
    counts = {sev: sum(1 for f in findings if f["severity"] == sev)
              for sev in ("high", "medium", "low")}
    verdict = ("fail" if counts["high"] else
               "warn" if counts["medium"] or counts["low"] else
               "pass_static_only")
    return {
        "label": LABEL, "mode": "static_only",
        "root": str(root), "verdict": verdict,
        "exit_code": 1 if verdict == "fail" else 0,
        "counts": {"files_scanned": scanned, "files_skipped": skipped,
                   "files_truncated": truncated,
                   "manifests": len(manifests),
                   "lockfiles": len(lockfiles),
                   "dependencies": len(dependencies),
                   "unpinned": sum(1 for d in dependencies
                                   if d["unpinned"]),
                   "findings": counts},
        "manifests": manifests, "lockfiles": lockfiles,
        "dependencies": dependencies, "findings": findings,
        "not_checked": [
            "runtime behaviour, authz, injection, SSRF, business logic",
            "server response headers (CSP header, HSTS) at serve time",
            "known-vulnerability databases for the listed dependencies",
            "git history (a removed secret may still live there)",
            "consent gating order for any tracker found"],
    }


def scan_for_actor(actor, path, max_files=MAX_FILES):
    """Dispatch entry: owner only, because this reads local files."""
    if not isinstance(actor, dict) or actor.get("role") != "owner":
        raise PermissionError("security scan desk is owner only")
    return scan_repo(path, max_files=max_files)


def receipt_md(receipt):
    c = receipt["counts"]
    lines = [f"# Security scan desk — {receipt['verdict'].upper()}",
             "", receipt["label"], "",
             f"- Root: `{receipt['root']}`",
             f"- Files scanned: {c['files_scanned']} "
             f"(skipped {c['files_skipped']}, "
             f"truncated {c['files_truncated']})",
             f"- Manifests: {c['manifests']} · lockfiles: "
             f"{c['lockfiles']} · dependencies: {c['dependencies']} "
             f"({c['unpinned']} unpinned)",
             f"- Findings: {c['findings']['high']} high, "
             f"{c['findings']['medium']} medium, "
             f"{c['findings']['low']} low", ""]
    for f in receipt["findings"]:
        where = f["path"] + (f":{f['line']}" if f["line"] else "")
        lines.append(f"- [{f['severity'].upper()}] {f['kind']} "
                     f"`{where}` — {f['detail']}")
    if not receipt["findings"]:
        lines.append("- No findings in the static checks above.")
    lines += ["", "Not checked by this scan:"]
    lines += [f"- {item}" for item in receipt["not_checked"]]
    return "\n".join(lines) + "\n"


def panel_snapshot(receipt=None):
    """What the panel shows before/without a scan: honest labels."""
    return {"title": "Security scan desk", "label": LABEL,
            "functioning": ["scan a local repo path (owner only)",
                            "dependency + lockfile inventory",
                            "redacted secret-shape detection",
                            "CSP presence/weakness in HTML",
                            "tracker-host presence gate"],
            "manual": ["judging whether a finding is a real, "
                       "exploitable vulnerability",
                       "rotating a leaked secret and purging history",
                       "verifying consent order in a real browser"],
            "not_built": ["penetration testing / exploit validation",
                          "known-vulnerability (CVE) lookup",
                          "autofix pull requests"],
            "receipt": receipt}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 1:
        print("usage: python -m kevoroom.security_desk <repo-path>",
              file=sys.stderr)
        return 2
    try:
        receipt = scan_repo(argv[0])
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(receipt_md(receipt), end="")
    return receipt["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
