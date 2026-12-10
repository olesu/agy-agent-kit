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
readonly LAYER_DIFF_GATE="${LAYER_DIFF_GATE:-$HOME/.gemini/config/plugins/atdd-kit/skills/implement-spec/scripts/check_layer_diff.py}"

usage() {
  printf 'Usage: %s [--fast] [--mode vertical|adapter|tidy] [--allow-protected <path>]...\n' \
    "$SCRIPT_NAME" >&2
  exit 2
}

validate_mode() {
  local mode="$1"
  case "$mode" in
    vertical|adapter|tidy)
      return 0
      ;;
    *)
      printf 'ERROR: Invalid --mode '\''%s'\'' (expected vertical, adapter, or tidy)\n' \
        "$mode" >&2
      exit 2
      ;;
  esac
}

is_sandboxed() {
  [[ -z "${DEVELOPER_DIR:-}" ]] && ! xcode-select -p >/dev/null 2>&1
}

verify_project_paths() {
  local key
  local dir
  [[ -f .agents/project.json ]] || return 0
  for key in specs_dir dsl_dir driver_dir sources_dir; do
    dir="$(jq -r ".$key // empty" .agents/project.json)"
    if [[ -n "$dir" && ! -d "$dir" ]]; then
      printf 'ERROR: .agents/project.json %s '\''%s'\'' does not exist\n' \
        "$key" "$dir" >&2
      exit 1
    fi
  done
}

verify_layer_diff() {
  local mode="$1"
  shift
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
  "${cmd[@]}"
}

verify_xcode_project() {
  local fast_mode="$1"
  [[ -n "$XCODE_PROJECT" ]] || return 0
  plutil -lint "${XCODE_PROJECT}/project.pbxproj" >/dev/null
  if [[ "$fast_mode" != "true" ]]; then
    xcodebuild -list -project "$XCODE_PROJECT" >/dev/null
  fi
}

run_swift_tests() {
  local sandboxed="$1"
  local output=""
  local status=0
  if [[ "$sandboxed" == "true" ]]; then
    output="$(
      CLANG_MODULE_CACHE_PATH="${SANDBOX_CACHE_PREFIX}-clang-cache" \
      swift test --package-path "$PACKAGE_PATH" --disable-sandbox \
        --cache-path "${SANDBOX_CACHE_PREFIX}-spm-cache" \
        --config-path "${SANDBOX_CACHE_PREFIX}-spm-config" \
        --security-path "${SANDBOX_CACHE_PREFIX}-spm-security" \
        --manifest-cache none 2>&1
    )" || status=$?
  else
    output="$(swift test --package-path "$PACKAGE_PATH" 2>&1)" || status=$?
  fi
  printf '%s\n' "$output"
  [[ "$status" -eq 0 ]] || return "$status"
  if ! grep -qE 'Test run with [1-9][0-9]* tests?|Executed [1-9][0-9]* test' <<< "$output"; then
    printf 'ERROR: swift test executed 0 tests\n' >&2
    return 1
  fi
}

run_xcode_build() {
  local fast_mode="$1"
  [[ -n "$XCODE_PROJECT" && "$fast_mode" == "false" ]] || return 0
  xcodebuild build \
    -project "$XCODE_PROJECT" \
    -scheme "$XCODE_SCHEME" \
    -destination "$XCODE_DESTINATION" \
    -quiet
}

main() {
  local fast_mode="false"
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
      --mode)
        [[ $# -ge 2 ]] || usage
        mode="$2"
        validate_mode "$mode"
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
  if [[ -n "$mode" ]]; then
    validate_mode "$mode"
  fi

  if is_sandboxed; then
    sandboxed="true"
    export DEVELOPER_DIR="/Applications/Xcode.app/Contents/Developer"
  fi
  swiftlint lint --strict
  markdownlint-cli2 .
  verify_project_paths
  verify_layer_diff "$mode" ${allow_args[@]+"${allow_args[@]}"}
  verify_xcode_project "$fast_mode"
  run_swift_tests "$sandboxed"
  run_xcode_build "$fast_mode"
}

main "$@"
