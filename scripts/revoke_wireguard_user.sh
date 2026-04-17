#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 3 ]]; then
  echo "Usage: $0 <username> <email> <config_path>" >&2
  exit 1
fi

USERNAME="$1"
EMAIL="$2"
CONFIG_PATH="$3"
MODE="${WG_PROVISION_MODE:-demo}"

if [[ "$MODE" == "demo" ]]; then
  if [[ -n "$CONFIG_PATH" && -f "$CONFIG_PATH" ]]; then
    rm -f "$CONFIG_PATH"
  fi
  echo "revoked-demo:$USERNAME"
  exit 0
fi

if [[ "$MODE" != "real" ]]; then
  echo "Unsupported WG_PROVISION_MODE: $MODE" >&2
  exit 1
fi

WG_INTERFACE="${WG_INTERFACE:?WG_INTERFACE is required}"

if ! command -v wg >/dev/null 2>&1; then
  echo "wg command not found" >&2
  exit 1
fi

if [[ -z "$CONFIG_PATH" || ! -f "$CONFIG_PATH" ]]; then
  echo "Config file not found for revoke: $CONFIG_PATH" >&2
  exit 1
fi

CLIENT_PRIVATE_KEY=$(awk -F'=' '/^PrivateKey[[:space:]]*=/{gsub(/[[:space:]]/,"",$2); print $2; exit}' "$CONFIG_PATH")
if [[ -z "$CLIENT_PRIVATE_KEY" ]]; then
  echo "Cannot parse PrivateKey from config" >&2
  exit 1
fi

CLIENT_PUBLIC_KEY=$(echo "$CLIENT_PRIVATE_KEY" | wg pubkey)

# Remove peer from runtime interface.
sudo wg set "$WG_INTERFACE" peer "$CLIENT_PUBLIC_KEY" remove

# Best-effort: remove generated client profile.
rm -f "$CONFIG_PATH"

echo "revoked-real:$USERNAME"
