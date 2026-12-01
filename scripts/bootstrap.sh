#!/bin/bash
# Website entry point, also sourced by install.sh for the Xcode preflight.
# Uses macOS Bash 3.2. Never resets a checkout, removes a source folder, or accepts an Apple license.
set -euo pipefail

GB_REPO_URL='https://github.com/Hydrazinev/goldfish-brain.git'

gb_say() { printf '\n==> %s\n' "$*"; }
gb_fail() { printf '\nProblem: %s\n' "$*" >&2; return 1; }

gb_require_macos() {
  [ "$(uname)" = Darwin ] || { gb_fail 'Goldfish Brain only runs on a Mac.'; return 1; }
  local gb_major
  gb_major="$(sw_vers -productVersion | cut -d. -f1)"
  [ "$gb_major" -ge 14 ] || { gb_fail 'Goldfish Brain needs macOS 14 or newer.'; return 1; }
}

gb_find_xcode() {
  local gb_candidate gb_app
  for gb_candidate in "${DEVELOPER_DIR:-}" "$(xcode-select -p 2>/dev/null || true)" \
      /Applications/Xcode.app/Contents/Developer "$HOME/Applications/Xcode.app/Contents/Developer"; do
    [ -n "$gb_candidate" ] || continue
    if [ -x "$gb_candidate/usr/bin/xcodebuild" ] && [ -d "$gb_candidate/Platforms/MacOSX.platform" ]; then
      printf '%s\n' "$gb_candidate"; return 0
    fi
    if [ -x "$gb_candidate/Contents/Developer/usr/bin/xcodebuild" ] && [ -d "$gb_candidate/Contents/Developer/Platforms/MacOSX.platform" ]; then
      printf '%s/Contents/Developer\n' "$gb_candidate"; return 0
    fi
  done
  # A versioned Xcode can coexist with Command Line Tools being globally selected.
  if command -v mdfind >/dev/null 2>&1; then
    while IFS= read -r gb_app; do
      if [ -x "$gb_app/Contents/Developer/usr/bin/xcodebuild" ] && [ -d "$gb_app/Contents/Developer/Platforms/MacOSX.platform" ]; then
        printf '%s/Contents/Developer\n' "$gb_app"; return 0
      fi
    done < <(mdfind 'kMDItemCFBundleIdentifier == "com.apple.dt.Xcode"' 2>/dev/null || true)
  fi
  return 1
}

gb_xcode_ready() {
  DEVELOPER_DIR="$1" "$1/usr/bin/xcodebuild" -version >/dev/null 2>&1 \
    && DEVELOPER_DIR="$1" "$1/usr/bin/xcodebuild" -checkFirstLaunchStatus >/dev/null 2>&1
}

gb_ensure_xcode() {
  local gb_dir='' gb_store_opened=0 gb_app_opened='' gb_waited=0
  local gb_limit="${GOLDFISHBRAIN_XCODE_WAIT_SECONDS:-7200}"
  case "$gb_limit" in ''|*[!0-9]*) gb_fail 'Xcode wait time must be a number of seconds.'; return 1;; esac
  while true; do
    if gb_dir="$(gb_find_xcode)"; then
      if gb_xcode_ready "$gb_dir"; then
        # Select tools for this installer only. Leave the Mac's global selection alone.
        export DEVELOPER_DIR="$gb_dir"
        gb_say 'Xcode is ready. Continuing installation.'
        return 0
      fi
      if [ "$gb_app_opened" != "$gb_dir" ]; then
        gb_say 'Finish Xcode setup: accept its license and install the required components in Xcode.'
        if open "${gb_dir%/Contents/Developer}"; then gb_app_opened="$gb_dir"; fi
      fi
    elif [ "$gb_store_opened" -eq 0 ]; then
      gb_say 'Full Xcode is needed to build the app. Opening its free Mac App Store page.'
      printf '%s\n' 'Click Get/Install and sign in if Apple asks. When it finishes, open Xcode once.' \
        'This Terminal window will continue automatically after Xcode setup is complete.' \
        'Command Line Tools alone are not enough. Xcode is a large download.' \
        'You can press Control-C and paste the same website command later; keep the downloaded folder.'
      open 'macappstore://apps.apple.com/app/id497799835' || true
      gb_store_opened=1
    fi
    if [ "$gb_waited" -ge "$gb_limit" ]; then
      gb_fail 'Xcode is not ready yet. Finish installing/opening Xcode, then paste the same website command again. No folder needs deleting.'
      return 1
    fi
    sleep 5
    gb_waited=$((gb_waited + 5))
    if [ $((gb_waited % 60)) -eq 0 ]; then
      printf '%s\n' 'Still waiting for Xcode. Complete its App Store installation and first-launch setup.'
    fi
  done
}

gb_is_repository() {
  local gb_remote gb_root gb_path
  [ -d "$1" ] || return 1
  gb_root="$(git -C "$1" rev-parse --show-toplevel 2>/dev/null || true)"
  gb_path="$(cd "$1" && pwd -P)"
  [ "$gb_root" = "$gb_path" ] || return 1
  gb_remote="$(git -C "$1" config --get remote.origin.url 2>/dev/null || true)"
  case "$gb_remote" in
    "$GB_REPO_URL"|'https://github.com/Hydrazinev/goldfish-brain'|'git@github.com:Hydrazinev/goldfish-brain.git') return 0;;
  esac
  return 1
}

gb_select_checkout() {
  local gb_root
  gb_root="$(git rev-parse --show-toplevel 2>/dev/null || true)"
  if [ -n "${GOLDFISHBRAIN_INSTALL_DIR:-}" ]; then
    GB_CHECKOUT_DIR="$GOLDFISHBRAIN_INSTALL_DIR"
  elif gb_is_repository "$PWD"; then
    GB_CHECKOUT_DIR="$PWD"
  elif [ -n "$gb_root" ] && gb_is_repository "$gb_root"; then
    GB_CHECKOUT_DIR="$gb_root"
  elif [ -e "$PWD/goldfish-brain" ]; then
    GB_CHECKOUT_DIR="$PWD/goldfish-brain"
  else
    GB_CHECKOUT_DIR="$HOME/goldfish-brain"
  fi
}

gb_ensure_checkout() {
  local gb_target="$1" gb_branch
  if [ -e "$gb_target" ]; then
    if ! gb_is_repository "$gb_target"; then
      gb_fail "The destination already exists and is not this project's checkout: $gb_target. It was left untouched. Set GOLDFISHBRAIN_INSTALL_DIR to a different folder."
      return 1
    fi
    gb_say "Reusing the existing download: $gb_target"
    gb_branch="$(git -C "$gb_target" symbolic-ref --short HEAD 2>/dev/null || true)"
    if [ "$gb_branch" = main ] && [ -z "$(git -C "$gb_target" status --porcelain)" ]; then
      git -C "$gb_target" pull --ff-only origin main || {
        gb_fail 'Could not safely update the existing download. Your files were kept. Check the connection and retry, or run ./install.sh from that folder.'
        return 1
      }
    else
      gb_say 'Keeping your local changes/branch; installing from this checkout without resetting it.'
    fi
  else
    gb_say "Downloading Goldfish Brain to $gb_target"
    git clone "$GB_REPO_URL" "$gb_target"
  fi
  [ -f "$gb_target/install.sh" ] && [ -f "$gb_target/mac/project.yml" ] || {
    gb_fail 'This download is incomplete. The folder was kept; installation cannot continue yet.'; return 1;
  }
}

gb_bootstrap_main() {
  trap 'printf "\nInstallation stopped. Paste the same website command to resume; keep the downloaded folder.\n" >&2; exit 130' INT TERM
  gb_require_macos
  gb_ensure_xcode
  gb_select_checkout
  gb_ensure_checkout "$GB_CHECKOUT_DIR"
  exec /bin/bash "$GB_CHECKOUT_DIR/install.sh"
}

if [ "${GOLDFISHBRAIN_BOOTSTRAP_SOURCE_ONLY:-0}" != 1 ]; then
  gb_bootstrap_main "$@"
fi
