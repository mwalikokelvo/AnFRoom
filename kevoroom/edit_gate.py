"""Approve-every-edit partner gate (original).

Lessons adopted from desktop coding-agent study, rebuilt for KevoRoom:
reads flow, edits/commands ask, upstream keys never reach the agent,
loopback adapter gets a temporary token, provider errors surface safely,
and a validation receipt separates proven from unverified.

Functioning honesty: ``decide(tool, approved=True)`` alone proves
nothing -- any caller can pass a boolean. The real gate is the
persisted request/approve/consume flow in ``partner_runs.py``: a
partner requests, the owner (never the requester) approves in the UI,
and the approval is consumed exactly once, bound to agent + tool +
summary hash, before it expires. ``decide`` here only classifies.
"""
import hashlib, hmac, json, re, secrets
from urllib.parse import urlparse

READ_TOOLS = {"read", "glob", "grep", "list", "search",
              "read_file", "list_files", "search_files", "grep_files",
              "view_file"}
ASK_TOOLS = {"edit", "write", "shell", "bash", "delete", "move",
             "network", "edit_file", "write_file", "create_file",
             "delete_file", "move_file", "rename_file", "apply_patch",
             "patch", "exec", "run_command", "terminal", "git_push",
             "git_commit", "http_post", "http_put", "http_delete",
             "upload", "send_message"}
SECRET_ENV = re.compile(
    r"(?i)(api[_-]?key|token|secret|password|passwd|credential|_key$|auth"
    r"|bearer|session|cookie|dsn|database_url|private|ssh_|_pat$|^pat$"
    r"|^aws_|^gcp_|^azure_|signing|webhook)")
_SECRET_VALUE = re.compile(
    r"(ghp_|gho_|github_pat_|sk[-_][A-Za-z0-9_-]{16,}|Bearer\s+\S{12,}"
    r"|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|https?://[^/\s:@]+:[^/\s:@]+@"
    r"|(?:password|passwd|api[_-]?key|secret|token)\s*(?:[:=]|is)\s*\S{8,})",
    re.I)
MAX_BODY = 4 * 1024 * 1024
_TOP_UP_HOST = "publikhq.com"


def _norm_tool(tool):
    return re.sub(r"[\s-]+", "_", str(tool or "").strip().lower())


def decide(tool, approved=False):
    """Classify a tool call. ``approved`` is a claim, not proof: the
    persisted flow in partner_runs is what makes an approval real."""
    tool = _norm_tool(tool)
    if tool in READ_TOOLS:
        return {"decision": "allow", "reason": "read-only tool"}
    if tool in ASK_TOOLS:
        return {"decision": "allow" if approved else "ask",
                "reason": "approved by user" if approved
                          else "edit/command needs approval"}
    return {"decision": "ask", "reason": "unknown tool defaults to ask"}


def clean_env(env):
    """Strip credential-shaped vars before spawning a partner engine.

    Both halves: secret-shaped names AND secret-shaped values under
    innocent names (a database URL with a password never rides along).
    """
    return {k: v for k, v in dict(env or {}).items()
            if v is not None and not SECRET_ENV.search(str(k))
            and not _SECRET_VALUE.search(str(v))}


def adapter_credential():
    """Temporary loopback credential; upstream key stays in main process."""
    return secrets.token_hex(32)


def check_adapter_token(given, expected):
    return bool(given and expected) and hmac.compare_digest(
        str(given), str(expected))


def validate_provider(base_url, model):
    u = urlparse(str(base_url or ""))
    local = u.hostname in {"localhost", "127.0.0.1", "::1"}
    if u.username or u.password:
        raise ValueError("provider URL must not embed credentials")
    if u.query or u.fragment:
        raise ValueError("provider URL must not carry a query or fragment "
                         "(keys never ride in URLs)")
    if not u.hostname:
        raise ValueError("provider URL needs a host")
    if u.scheme != "https" and not (u.scheme == "http" and local):
        raise ValueError("provider must be https, or http on loopback only")
    if not str(model or "").strip():
        raise ValueError("model id required")
    return {"base_url": str(base_url).rstrip("/"),
            "model": str(model).strip(), "local": local}


def choose_provider(own_key_saved, publik_ready):
    if own_key_saved:
        return "own-key"
    return "publik" if publik_ready else "none"


def body_ok(size):
    if isinstance(size, bool) or not isinstance(size, int):
        return False
    return 0 <= size < MAX_BODY


def safe_top_up(url, allowed_host=None):
    """Top-up links only ever point at the one known host.

    ``allowed_host`` is accepted for old callers and ignored: a caller
    that can name the host can launder a phishing link through here.
    """
    u = urlparse(str(url or ""))
    if u.scheme == "https" and u.hostname == _TOP_UP_HOST \
            and not u.username and not u.password:
        return str(url)
    return None


def payment_error(payload):
    err = (payload or {}).get("error") or {}
    msg = str(err.get("message") or "Balance needed.")[:300]
    if _SECRET_VALUE.search(msg):
        msg = "Balance needed."  # provider text never echoes a secret
    link = safe_top_up(err.get("top_up_url"))
    return {"status": 402, "message": msg,
            **({"top_up_url": link} if link else {})}


def saved_key_label(saved):
    """Show saved state without ever echoing the key."""
    return "Saved — replace to change" if saved else "Not saved"


def validation_receipt(proven, unverified):
    body = {"proven": list(proven), "unverified": list(unverified)}
    body["receipt"] = hashlib.sha256(
        json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]
    return body
