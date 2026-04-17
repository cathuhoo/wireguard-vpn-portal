#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 3 ]]; then
  echo "Usage: $0 <username> <email> <output_dir>" >&2
  exit 1
fi

USERNAME="$1"
EMAIL="$2"
OUTPUT_DIR="$3"
MODE="${WG_PROVISION_MODE:-demo}"
mkdir -p "$OUTPUT_DIR"

if [[ "$MODE" == "demo" ]]; then
  CONFIG_FILE="$OUTPUT_DIR/${USERNAME}.conf"
  cat > "$CONFIG_FILE" <<EOC
# Demo config generated at $(date -u)
# Set provision_mode = "real" in config.toml for production provisioning.
[Interface]
PrivateKey = REPLACE_ME
Address = 10.0.0.2/32
DNS = 1.1.1.1

[Peer]
PublicKey = REPLACE_ME
PresharedKey = REPLACE_ME
AllowedIPs = 0.0.0.0/0, ::/0
Endpoint = vpn.example.com:51820
PersistentKeepalive = 25
EOC

  echo "$CONFIG_FILE"
  exit 0
fi

if [[ "$MODE" != "real" ]]; then
  echo "Unsupported WG_PROVISION_MODE: $MODE" >&2
  exit 1
fi

# --- real mode requirements ---
# Required values (normally injected from config.toml by app.py):
# WG_INTERFACE=wg0
# WG_SERVER_PUBLIC_KEY=<server-public-key>
# WG_SERVER_ENDPOINT=vpn.example.com:51820
# WG_CLIENT_DNS=1.1.1.1
# WG_ALLOWED_IPS=0.0.0.0/0,::/0
# WG_CLIENT_NETWORK=10.0.0
# WG_CLIENT_IP_START=10

WG_INTERFACE="${WG_INTERFACE:?WG_INTERFACE is required}"
WG_SERVER_PUBLIC_KEY="${WG_SERVER_PUBLIC_KEY:?WG_SERVER_PUBLIC_KEY is required}"
WG_SERVER_ENDPOINT="${WG_SERVER_ENDPOINT:?WG_SERVER_ENDPOINT is required}"
WG_CLIENT_DNS="${WG_CLIENT_DNS:-1.1.1.1}"
WG_ALLOWED_IPS="${WG_ALLOWED_IPS:-0.0.0.0/0,::/0}"
WG_CLIENT_NETWORK="${WG_CLIENT_NETWORK:-10.0.0}"
WG_CLIENT_IP_START="${WG_CLIENT_IP_START:-10}"

if ! command -v wg >/dev/null 2>&1; then
  echo "wg command not found" >&2
  exit 1
fi

STATE_DIR="/var/lib/wg-portal"
sudo mkdir -p "$STATE_DIR"
sudo touch "$STATE_DIR/next_ip"

NEXT_FILE="$STATE_DIR/next_ip"
if [[ ! -s "$NEXT_FILE" ]]; then
  echo "$WG_CLIENT_IP_START" | sudo tee "$NEXT_FILE" >/dev/null
fi

NEXT_IP=$(sudo cat "$NEXT_FILE")
CLIENT_IP="$WG_CLIENT_NETWORK.$NEXT_IP"
NEXT_IP=$((NEXT_IP + 1))
echo "$NEXT_IP" | sudo tee "$NEXT_FILE" >/dev/null

CLIENT_PRIVATE_KEY=$(wg genkey)
CLIENT_PUBLIC_KEY=$(echo "$CLIENT_PRIVATE_KEY" | wg pubkey)
CLIENT_PRESHARED_KEY=$(wg genpsk)

# Add peer to runtime interface
PSK_FILE=$(mktemp)
trap 'rm -f "$PSK_FILE"' EXIT
echo "$CLIENT_PRESHARED_KEY" > "$PSK_FILE"
sudo wg set "$WG_INTERFACE" peer "$CLIENT_PUBLIC_KEY" preshared-key "$PSK_FILE" allowed-ips "$CLIENT_IP/32"

# Persist peer config
WG_CONF="/etc/wireguard/${WG_INTERFACE}.conf"
if [[ -f "$WG_CONF" ]]; then
  sudo bash -c "cat >> '$WG_CONF'" <<EOP

# user: $USERNAME <$EMAIL>
[Peer]
PublicKey = $CLIENT_PUBLIC_KEY
PresharedKey = $CLIENT_PRESHARED_KEY
AllowedIPs = $CLIENT_IP/32
EOP
fi

CONFIG_FILE="$OUTPUT_DIR/${USERNAME}.conf"
cat > "$CONFIG_FILE" <<EOC
[Interface]
PrivateKey = $CLIENT_PRIVATE_KEY
Address = $CLIENT_IP/32
DNS = $WG_CLIENT_DNS

[Peer]
PublicKey = $WG_SERVER_PUBLIC_KEY
PresharedKey = $CLIENT_PRESHARED_KEY
AllowedIPs = $WG_ALLOWED_IPS
Endpoint = $WG_SERVER_ENDPOINT
PersistentKeepalive = 25
EOC

echo "$CONFIG_FILE"
