"""Secret and credential leak guard scanning newly added lines."""

from __future__ import annotations

import re

from guard_models import Finding, StaticGuardPolicy, parse_added_line_numbers


_PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"
)
_PROVIDER_TOKEN_RES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("AWS key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36}\b")),
    ("GitHub PAT", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}\b")),
    ("API secret key", re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b")),
    ("Stripe live key", re.compile(r"\bsk_live_[0-9A-Za-z]{20,}\b")),
)
_HARDCODED_ASSIGN_RE = re.compile(
    r"\b(?:api_key|apikey|secret_key|client_secret|access_token|"
    + r"auth_token|private_key|password|passwd)\b\s*[:=]\s*[\"']([^\"'\s]{12,})[\"']",
    re.IGNORECASE,
)
_REGEX_HINT_RE = re.compile(r"\bre\.compile\b|(?<!\w)r[\"']")
_PLACEHOLDER_SUBSTRINGS = (
    "example",
    "dummy",
    "fake",
    "test",
    "mock",
    "placeholder",
    "changeme",
    "your_",
    "xxxx",
    "redacted",
    "123456",
    "<",
    "$",
    "{",
)


def _is_placeholder(value: str) -> bool:
    lowered = value.lower()
    return any(token in lowered for token in _PLACEHOLDER_SUBSTRINGS)


def _scan_line(line_no: int, line: str) -> list[Finding]:
    hits: list[Finding] = []
    if _PRIVATE_KEY_RE.search(line):
        hits.append(
            Finding("secret", line_no, "private-key", "Detected private key header.")
        )
    for label, pattern in _PROVIDER_TOKEN_RES:
        if pattern.search(line):
            hits.append(
                Finding("secret", line_no, "provider-token", f"Detected potential {label}.")
            )
    if not _REGEX_HINT_RE.search(line):
        match = _HARDCODED_ASSIGN_RE.search(line)
        if match and not _is_placeholder(match.group(1)):
            hits.append(
                Finding(
                    "secret",
                    line_no,
                    "hardcoded-secret",
                    "Detected hardcoded credential assignment.",
                )
            )
    return hits


def check_secrets(
    current_source: str,
    diff_text: str | None,
    policy: StaticGuardPolicy,
) -> tuple[Finding, ...]:
    """Scan added lines (or whole file if untracked) for secrets and tokens."""
    if not policy.secret_guard:
        return ()
    added = parse_added_line_numbers(diff_text) if diff_text is not None else None
    findings: list[Finding] = []
    for line_no, line in enumerate(current_source.splitlines(), start=1):
        if added is not None and line_no not in added:
            continue
        findings.extend(_scan_line(line_no, line))
    return tuple(findings)
