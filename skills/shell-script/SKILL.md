---
name: shell-script
description: >-
  Enforces structured, macOS Bash 3.2-compatible shell scripting with strict
  error handling, small single-purpose functions, flat main orchestration, and
  mandatory bash -n plus shellcheck verification. Use whenever creating,
  editing, refactoring, or reviewing Bash or shell scripts.
---

# Structured Shell Scripting

Apply these rules whenever creating, editing, refactoring, or reviewing Bash or
shell scripts so they stay readable, fail fast on errors, and run cleanly under
macOS default `/bin/bash` (3.2).

## Structure & Style Guardrails

- **Strict Mode & Shebang:** Start scripts with `#!/usr/bin/env bash` and
  `set -euo pipefail`.
- **Functions Only:** Keep all executable logic inside small, single-purpose
  named functions. Top-level code may contain only strict mode, `readonly`
  constants, function definitions, and a single `main "$@"` call at the end.
- **Flat `main "$@"` Orchestration:** Keep `main` at one abstraction level so it
  reads like a concise step-by-step outline, delegating low-level work to helper
  functions.
- **Scoped Variables:** Declare function variables with `local`; avoid leaking
  mutable globals across functions.
- **Safe Expansions & Temp Files:** Quote all expansions (`"$var"`, `"$@"`),
  prefer `printf '%s\n'` over `echo` for variable data, use `[[ ... ]]` for
  tests, and clean up temporary files via `mktemp` plus `trap cleanup EXIT`.
- **Noisy-Runner Diagnostic Logs:** For noisy verify/test runners
  (`xcodebuild`, Gradle, Playwright), avoid flags like `-quiet` that swallow
  failure diagnostics. Redirect full unfiltered output to a deterministic
  persistent log file (`/tmp/<project>-<check>.log` — kept after exit for
  inspection, unlike ephemeral `mktemp` scratch files) and emit a single
  summary line: `PASS: <check>` or
  `FAIL: <check> (exit N); full log: /tmp/<project>-<check>.log`.
- **No Speculative YAGNI Branches:** Do not add unused CLI flags, speculative
  fallback paths, unrequested platform shims, or dead helper functions. Fail
  fast with a clear message to `stderr` (`>&2`) and a non-zero exit code.

## macOS Bash 3.2 Compatibility

Target macOS's default `/bin/bash` (3.2.57) and avoid Bash 4+ extensions:

- Avoid `declare -A` (associative arrays), `mapfile` / `readarray`,
  `${var,,}` / `${var^^}`, `|&`, `&>>`, `coproc`, negative array indices
  (`${arr[-1]}`), and `local -n` namerefs.
- Use compatible alternatives instead: `while IFS= read -r line`, `tr` or
  `case`, and `2>&1 |`.
- Under `set -u`, expand possibly empty arrays safely using
  `${arr[@]+"${arr[@]}"}`.

## Exit-Code Safety

- **Never Mask Command Failures (`SC2155`):** Combining `local`, `export`, or
  `readonly` with command substitution discards the command's exit status even
  under `set -e`. Always split declaration and assignment:

  ```bash
  local output
  output="$(some_command)"
  ```

- **Intentional Exit-Code Checks:** When inspecting a non-zero exit code under
  `set -e`, capture it explicitly rather than ignoring errors silently:

  ```bash
  local rc=0
  some_command || rc=$?
  ```

## Reference Skeleton

```bash
#!/usr/bin/env bash
set -euo pipefail

readonly SCRIPT_NAME="${0##*/}"

die() {
  printf '%s: %s\n' "$SCRIPT_NAME" "$*" >&2
  exit 1
}

read_version() {
  local target_file="$1"
  local raw_version
  [[ -f "$target_file" ]] || die "missing file: $target_file"
  raw_version="$(head -n 1 "$target_file")"
  printf '%s\n' "$raw_version"
}

main() {
  local target_file="${1:-}"
  local version
  [[ -n "$target_file" ]] || die "usage: $SCRIPT_NAME <file>"
  version="$(read_version "$target_file")"
  printf 'Version: %s\n' "$version"
}

main "$@"
```

## Verification

- Always run `bash -n <script>` and `shellcheck <script>` before finishing.
- Fix all `shellcheck` warnings instead of suppressing them with
  `# shellcheck disable=...`. If an override is genuinely unavoidable, document
  the reason on the preceding line.
- If the script is meant to be executed directly, ensure it has the executable
  bit (`chmod +x`) and verify its behavior with a realistic invocation.
