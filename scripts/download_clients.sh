#!/usr/bin/env bash
set -euo pipefail

BASE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
DOWNLOAD_DIR="$BASE_DIR/downloads"
mkdir -p "$DOWNLOAD_DIR"

WINDOWS_URL="https://download.wireguard.com/windows-client/wireguard-installer.exe"
MACOS_URL="https://github.com/mintc2/wireguard-macos-app/releases/download/v1.0.16/wireguard_1_0_16.zip"
ANDROID_URL="https://download.wireguard.com/android-client/com.wireguard.android-1.0.20260315.apk"
LINUX_URL="https://git.zx2c4.com/wireguard-tools/snapshot/wireguard-tools-master.tar.xz"

echo "[1/4] 下载 Windows 客户端..."
curl -fL "$WINDOWS_URL" -o "$DOWNLOAD_DIR/wireguard-installer.exe"

echo "[2/4] 下载 macOS 客户端（Universal）..."
curl -fL "$MACOS_URL" -o "$DOWNLOAD_DIR/wireguard-macos-v1.0.16-universal.zip"

echo "[3/4] 下载 Android 客户端..."
curl -fL "$ANDROID_URL" -o "$DOWNLOAD_DIR/com.wireguard.android-1.0.20260315.apk"

echo "[4/4] 下载 Linux 客户端工具（源码快照）..."
curl -fL "$LINUX_URL" -o "$DOWNLOAD_DIR/wireguard-tools-master.tar.xz"

echo "下载完成:"
ls -lh "$DOWNLOAD_DIR"
