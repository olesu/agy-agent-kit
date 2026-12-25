#!/usr/bin/env bash
set -euo pipefail

readonly SCRIPT_NAME="${0##*/}"
# Customize to "." for a standalone Swift package repository.
readonly PACKAGE_PATH="Packages/YourPackage"
# Set to "" for SwiftPM-only repositories without an Xcode project.
readonly XCODE_PROJECT="YourApp.xcodeproj"
readonly XCODE_SCHEME="YourApp"
readonly XCODE_DESTINATION="platform=macOS"
readonly SANDBOX_CACHE_PREFIX="/tmp/swift-verify"
# Customize to match your repository slug for persistent diagnostic logs.
readonly LOG_PREFIX="/tmp/your-app"
readonly LAYER_DIFF_GATE="${LAYER_DIFF_GATE:-$HOME/.gemini/config/plugins/atdd-kit/skills/implement-spec/scripts/check_layer_diff.py}"
readonly COMPLEXITY_GUARD="${COMPLEXITY_GUARD:-$HOME/.gemini/config/plugins/complexity-guard/scripts/complexity_guard_hook.py}"
readonly STATIC_GUARD="${STATIC_GUARD:-$HOME/.gemini/config/plugins/static-guard/scripts/static_guard_hook.py}"

usage() {
  printf 'Usage: %s [--fast] [--target <Target>] [--filter <Pattern>] [--verbose] [--mode <mode>] [--allow-protected <path>]...\n' \
    "$SCRIPT_NAME" >&2
  exit 2
}

is_sandboxed() {
  [[ -z "${DEVELOPER_DIR:-}" ]] && ! xcode-select -p >/dev/null 2>&1
}

run_quiet_step() {
  local label="$1"
  local verbose="$2"
  shift 2
  local output=""
  local status=0
  output="$("$@" 2>&1)" || status=$?
  if [[ "$status" -ne 0 ]]; then
    printf 'FAIL: %s (exit %s)\n' "$label" "$status" >&2
    if [[ -n "$output" ]]; then
      printf '%s\n' "$output" >&2
    fi
    return "$status"
  fi
  if [[ "$verbose" == "true" && -n "$output" ]]; then
    printf '%s\n' "$output"
  fi
  printf 'OK: %s\n' "$label"
}

run_logged_step() {
  local label="$1"
  local check_slug="$2"
  local verbose="$3"
  shift 3
  local log_file="${LOG_PREFIX}-${check_slug}.log"
  local status=0
  "$@" >"$log_file" 2>&1 || status=$?
  if [[ "$status" -ne 0 ]]; then
    printf 'FAIL: %s (exit %s); full log: %s\n' \
      "$label" "$status" "$log_file" >&2
    return "$status"
  fi
  if [[ "$verbose" == "true" ]]; then
    cat "$log_file"
  fi
  printf 'PASS: %s\n' "$label"
}

verify_project_paths() {
  local key
  local dir
  [[ -f .agents/project.json ]] || return 0
  for key in specs_dir dsl_dir driver_dir sources_dir e2e_dir; do
    dir="$(jq -r ".$key // empty" .agents/project.json)"
    if [[ -n "$dir" && ! -d "$dir" ]]; then
      printf 'ERROR: .agents/project.json %s '\''%s'\'' does not exist\n' \
        "$key" "$dir" >&2
      exit 1
    fi
  done
  printf 'OK: project paths\n'
}

verify_layer_diff() {
  local mode="$1"
  local verbose="$2"
  shift 2
  [[ -n "$mode" ]] || return 0
  if [[ ! -f "$LAYER_DIFF_GATE" ]]; then
    printf 'ERROR: Layer-Diff Gate script not found: %s\n' "$LAYER_DIFF_GATE" >&2
    exit 1
  fi
  local -a cmd=(python3 -B "$LAYER_DIFF_GATE" --mode "$mode" --repo .)
  local pattern
  for pattern in "$@"; do
    cmd+=(--allow-protected "$pattern")
  done
  run_quiet_step "layer-diff gate ($mode)" "$verbose" "${cmd[@]}"
}

verify_complexity_guard() {
  local verbose="$1"
  if [[ ! -f "$COMPLEXITY_GUARD" ]]; then
    printf 'SKIP: complexity guard (not installed: %s)\n' "$COMPLEXITY_GUARD"
    return 0
  fi
  run_quiet_step "complexity guard (changed files)" "$verbose" \
    python3 -B "$COMPLEXITY_GUARD" --check-changed --repo .
}

verify_static_guard() {
  local verbose="$1"
  if [[ ! -f "$STATIC_GUARD" ]]; then
    printf 'SKIP: static guard (not installed: %s)\n' "$STATIC_GUARD"
    return 0
  fi
  run_quiet_step "static guard (changed files)" "$verbose" \
    python3 -B "$STATIC_GUARD" --check-changed --repo .
}

verify_xcode_project() {
  local fast_mode="$1"
  local verbose="$2"
  [[ -n "$XCODE_PROJECT" ]] || return 0
  run_quiet_step "xcode project lint" "$verbose" \
    plutil -lint "${XCODE_PROJECT}/project.pbxproj"
  if [[ "$fast_mode" != "true" ]]; then
    run_quiet_step "xcodebuild -list" "$verbose" \
      xcodebuild -list -project "$XCODE_PROJECT"
  fi
}

build_swift_test_filter() {
  local target="$1"
  local filter="$2"
  if [[ -n "$target" && -n "$filter" ]]; then
    printf '^%s\\..*%s\n' "$target" "$filter"
  elif [[ -n "$target" ]]; then
    printf '^%s\\.\n' "$target"
  elif [[ -n "$filter" ]]; then
    printf '%s\n' "$filter"
  fi
}

describe_test_scope() {
  local target="$1"
  local filter="$2"
  if [[ -n "$target" && -n "$filter" ]]; then
    printf '%s / %s\n' "$target" "$filter"
  elif [[ -n "$target" ]]; then
    printf '%s\n' "$target"
  elif [[ -n "$filter" ]]; then
    printf '%s\n' "$filter"
  else
    printf 'all\n'
  fi
}

run_swift_tests() {
  local sandboxed="$1"
  local target="$2"
  local filter="$3"
  local verbose="$4"
  local combined_filter
  local scope
  local output=""
  local status=0
  local summary=""

  combined_filter="$(build_swift_test_filter "$target" "$filter")"
  scope="$(describe_test_scope "$target" "$filter")"

  local -a cmd=(swift test --package-path "$PACKAGE_PATH")
  if [[ "$sandboxed" == "true" ]]; then
    cmd+=(
      --disable-sandbox
      --cache-path "${SANDBOX_CACHE_PREFIX}-spm-cache"
      --config-path "${SANDBOX_CACHE_PREFIX}-spm-config"
      --security-path "${SANDBOX_CACHE_PREFIX}-spm-security"
      --manifest-cache none
    )
  fi
  if [[ -n "$combined_filter" ]]; then
    cmd+=(--filter "$combined_filter")
  fi

  if [[ "$sandboxed" == "true" ]]; then
    output="$(
      CLANG_MODULE_CACHE_PATH="${SANDBOX_CACHE_PREFIX}-clang-cache" \
      "${cmd[@]}" 2>&1
    )" || status=$?
  else
    output="$("${cmd[@]}" 2>&1)" || status=$?
  fi

  if [[ "$status" -ne 0 ]]; then
    printf 'FAIL: swift test (%s) (exit %s)\n' "$scope" "$status" >&2
    printf '%s\n' "$output" >&2
    return "$status"
  fi

  summary="$(
    grep -E 'Test run with [1-9][0-9]* tests?|Executed [1-9][0-9]* test' \
      <<< "$output" | tail -n 1 || true
  )"
  if [[ -z "$summary" ]]; then
    printf '%s\n' "$output" >&2
    printf 'ERROR: swift test (%s) executed 0 tests\n' "$scope" >&2
    return 1
  fi

  if [[ "$verbose" == "true" ]]; then
    printf '%s\n' "$output"
  fi
  printf 'OK: swift test (%s) — %s\n' "$scope" "$summary"
}

run_xcode_build() {
  local fast_mode="$1"
  local verbose="$2"
  [[ -n "$XCODE_PROJECT" && "$fast_mode" == "false" ]] || return 0
  run_logged_step "xcodebuild ($XCODE_SCHEME)" "xcodebuild" "$verbose" \
    xcodebuild build \
      -project "$XCODE_PROJECT" \
      -scheme "$XCODE_SCHEME" \
      -destination "$XCODE_DESTINATION"
}

main() {
  local fast_mode="false"
  local verbose="false"
  local target=""
  local filter=""
  local mode="${ATDD_MODE:-}"
  local has_allow_protected="false"
  local -a allow_args=()
  local sandboxed="false"

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --fast)
        fast_mode="true"
        shift
        ;;
      --target)
        [[ $# -ge 2 ]] || usage
        target="$2"
        shift 2
        ;;
      --filter)
        [[ $# -ge 2 ]] || usage
        filter="$2"
        shift 2
        ;;
      --verbose)
        verbose="true"
        shift
        ;;
      --mode)
        [[ $# -ge 2 && -n "$2" ]] || usage
        mode="$2"
        shift 2
        ;;
      --allow-protected)
        [[ $# -ge 2 ]] || usage
        allow_args+=("$2")
        has_allow_protected="true"
        shift 2
        ;;
      *)
        usage
        ;;
    esac
  done

  if [[ "$has_allow_protected" == "true" && -z "$mode" ]]; then
    printf 'ERROR: --allow-protected requires --mode\n' >&2
    exit 2
  fi

  if is_sandboxed; then
    sandboxed="true"
    export DEVELOPER_DIR="/Applications/Xcode.app/Contents/Developer"
  fi
  run_quiet_step "swiftlint" "$verbose" swiftlint lint --strict
  run_quiet_step "markdownlint" "$verbose" markdownlint-cli2 .
  verify_project_paths
  verify_layer_diff "$mode" "$verbose" ${allow_args[@]+"${allow_args[@]}"}
  verify_complexity_guard "$verbose"
  verify_static_guard "$verbose"
  verify_xcode_project "$fast_mode" "$verbose"
  run_swift_tests "$sandboxed" "$target" "$filter" "$verbose"
  run_xcode_build "$fast_mode" "$verbose"
}

main "$@"
