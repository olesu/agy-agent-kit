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

parse_fast_mode() {
  if [[ $# -gt 1 ]]; then
    printf 'Usage: %s [--fast]\n' "$SCRIPT_NAME" >&2
    exit 2
  fi
  case "${1:-}" in
    "")
      printf 'false\n'
      ;;
    --fast)
      printf 'true\n'
      ;;
    *)
      printf 'Usage: %s [--fast]\n' "$SCRIPT_NAME" >&2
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
  local fast_mode
  local sandboxed="false"
  fast_mode="$(parse_fast_mode "$@")"
  if is_sandboxed; then
    sandboxed="true"
    export DEVELOPER_DIR="/Applications/Xcode.app/Contents/Developer"
  fi
  swiftlint lint --strict
  markdownlint-cli2 .
  verify_project_paths
  verify_xcode_project "$fast_mode"
  run_swift_tests "$sandboxed"
  run_xcode_build "$fast_mode"
}

main "$@"
