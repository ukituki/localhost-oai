#!/usr/bin/env bash
# Flash Raspberry Pi OS with WiFi, SSH pubkey auth, and raspberry user.
#
# Usage:
#   WIFI_SSID="MyNetwork" WIFI_PASSWORD="secret" \
#   SSH_PUBKEY_FILE="$HOME/.ssh/id_ed25519_github_lwrobel.pub" \
#   ./flash-pi.sh /dev/disk4
#
# Or set DISK_VOLUME to a mounted boot volume name after manual flash:
#   DISK_VOLUME="bootfs" ./flash-pi.sh --config-only

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BUILD_DIR="${SCRIPT_DIR}/.pi-flash-build"

# --- defaults (override via env) ---
WIFI_SSID="${WIFI_SSID:-}"
WIFI_PASSWORD="${WIFI_PASSWORD:-}"
WIFI_COUNTRY="${WIFI_COUNTRY:-PL}"
HOSTNAME="${HOSTNAME:-raspberrypi}"
USERNAME="${USERNAME:-raspberry}"
USER_PASSWORD="${USER_PASSWORD:-raspberry}"
SSH_PUBKEY_FILE="${SSH_PUBKEY_FILE:-$HOME/.ssh/id_ed25519_github_lwrobel.pub}"
PI_OS_IMAGE_URL="${PI_OS_IMAGE_URL:-https://downloads.raspberrypi.com/raspios_lite_arm64/images/raspios_lite_arm64-2024-11-19/2024-11-19-raspios-bookworm-arm64-lite.img.xz}"
IMAGER="/Applications/Raspberry Pi Imager.app/Contents/MacOS/rpi-imager"

usage() {
  cat <<'EOF'
Flash Raspberry Pi OS headless with WiFi + SSH key login.

Required env vars:
  WIFI_SSID          WiFi network name
  WIFI_PASSWORD      WiFi password

Optional env vars:
  WIFI_COUNTRY       ISO country code (default: PL)
  HOSTNAME           Pi hostname (default: raspberrypi)
  USERNAME           Login user (default: raspberry)
  USER_PASSWORD      Login password (default: raspberry)
  SSH_PUBKEY_FILE    Path to your .pub key (default: ~/.ssh/id_ed25519_github_lwrobel.pub)
  PI_OS_IMAGE_URL    Image .img.xz URL (default: latest lite arm64)

Modes:
  ./flash-pi.sh /dev/diskN          Full flash: download image, write disk, inject config
  ./flash-pi.sh --config-only       Only write cloud-init to mounted boot volume (DISK_VOLUME=bootfs)

Examples:
  WIFI_SSID="Home" WIFI_PASSWORD="pass123" ./flash-pi.sh /dev/disk4
  DISK_VOLUME=bootfs ./flash-pi.sh --config-only
EOF
}

require_vars() {
  if [[ -z "$WIFI_SSID" || -z "$WIFI_PASSWORD" ]]; then
    echo "Error: WIFI_SSID and WIFI_PASSWORD are required." >&2
    usage
    exit 1
  fi
  if [[ ! -f "$SSH_PUBKEY_FILE" ]]; then
    echo "Error: SSH pubkey not found: $SSH_PUBKEY_FILE" >&2
    exit 1
  fi
}

read_pubkey() {
  tr -d '\n' < "$SSH_PUBKEY_FILE"
}

generate_user_data() {
  local pubkey="$1"
  local out="$2"
  cat > "$out" <<EOF
#cloud-config

hostname: ${HOSTNAME}
manage_etc_hosts: true
timezone: Europe/Warsaw

users:
  - name: ${USERNAME}
    groups: users,adm,dialout,audio,netdev,video,plugdev,cdrom,games,input,gpio,spi,i2c,render,sudo
    shell: /bin/bash
    lock_passwd: false
    plain_text_password: ${USER_PASSWORD}
    ssh_authorized_keys:
      - ${pubkey}
    sudo: ALL=(ALL) NOPASSWD:ALL

enable_ssh: true
ssh_pwauth: true
EOF
}

generate_network_config() {
  local out="$1"
  # Escape SSID for YAML double-quoted string
  local ssid_escaped="${WIFI_SSID//\\/\\\\}"
  ssid_escaped="${ssid_escaped//\"/\\\"}"
  local pass_escaped="${WIFI_PASSWORD//\\/\\\\}"
  pass_escaped="${pass_escaped//\"/\\\"}"

  cat > "$out" <<EOF
network:
  version: 2
  wifis:
    renderer: NetworkManager
    wlan0:
      dhcp4: true
      regulatory-domain: "${WIFI_COUNTRY}"
      access-points:
        "${ssid_escaped}":
          password: "${pass_escaped}"
      optional: true
EOF
}

write_boot_config() {
  local boot_mount="$1"
  local pubkey
  pubkey="$(read_pubkey)"

  mkdir -p "$BUILD_DIR"
  generate_user_data "$pubkey" "$BUILD_DIR/user-data"
  generate_network_config "$BUILD_DIR/network-config"

  echo "Writing cloud-init config to ${boot_mount}..."
  cp "$BUILD_DIR/user-data" "$boot_mount/user-data"
  cp "$BUILD_DIR/network-config" "$boot_mount/network-config"

  # Ensure meta-data exists (cloud-init needs it)
  if [[ ! -f "$boot_mount/meta-data" ]]; then
    echo "instance-id: pi-$(date +%s)" > "$boot_mount/meta-data"
    echo "local-hostname: ${HOSTNAME}" >> "$boot_mount/meta-data"
  fi

  # Legacy fallback: empty ssh file
  touch "$boot_mount/ssh"

  echo "Done. Boot partition configured."
  echo "  User:     ${USERNAME}"
  echo "  Password: ${USER_PASSWORD}"
  echo "  SSH key:  ${SSH_PUBKEY_FILE}"
  echo "  WiFi:     ${WIFI_SSID}"
  echo ""
  echo "Eject SD card, insert into Pi, power on, then:"
  echo "  ssh ${USERNAME}@${HOSTNAME}.local"
  echo "  # or: ssh ${USERNAME}@<pi-ip-address>"
}

find_boot_mount() {
  local vol="${DISK_VOLUME:-bootfs}"
  if [[ -d "/Volumes/${vol}" ]]; then
    echo "/Volumes/${vol}"
    return 0
  fi
  # Try common names
  for candidate in bootfs boot firmware BOOT; do
    if [[ -d "/Volumes/${candidate}" ]]; then
      echo "/Volumes/${candidate}"
      return 0
    fi
  done
  return 1
}

download_image() {
  mkdir -p "$BUILD_DIR"
  local url="$PI_OS_IMAGE_URL"
  local filename
  filename="$(basename "$url")"
  local dest="$BUILD_DIR/$filename"

  if [[ -f "${dest%.xz}" ]]; then
    echo "${dest%.xz}"
    return 0
  fi

  if [[ ! -f "$dest" ]]; then
    echo "Downloading ${url}..."
    curl -L --progress-bar -o "$dest" "$url"
  fi

  if [[ ! -f "${dest%.xz}" ]]; then
    echo "Decompressing ${filename}..."
    xz -dk "$dest"
  fi

  echo "${dest%.xz}"
}

install_imager() {
  if [[ -x "$IMAGER" ]]; then
    return 0
  fi
  echo "Installing Raspberry Pi Imager..."
  brew install --cask raspberry-pi-imager
}

flash_disk() {
  local disk="$1"
  local image
  image="$(download_image)"

  install_imager

  local pubkey
  pubkey="$(read_pubkey)"
  mkdir -p "$BUILD_DIR"
  generate_user_data "$pubkey" "$BUILD_DIR/user-data"
  generate_network_config "$BUILD_DIR/network-config"

  echo ""
  echo "About to ERASE and flash ${disk} with Raspberry Pi OS Lite (arm64)."
  echo "Disk info:"
  diskutil info "$disk" | grep -E 'Device Node|Media Name|Total Size' || true
  echo ""
  read -r -p "Type YES to continue: " confirm
  if [[ "$confirm" != "YES" ]]; then
    echo "Aborted."
    exit 1
  fi

  # Unmount all volumes on the disk
  diskutil unmountDisk force "$disk"

  echo "Flashing (this takes several minutes)..."
  sudo "$IMAGER" --cli \
    --cloudinit-userdata "$BUILD_DIR/user-data" \
    --cloudinit-networkconfig "$BUILD_DIR/network-config" \
    --disable-verify \
    "$image" \
    "$disk"

  echo "Waiting for boot partition to mount..."
  sleep 3

  local boot_mount
  if boot_mount="$(find_boot_mount)"; then
    write_boot_config "$boot_mount"
  else
    echo "Boot volume not auto-mounted. Run config-only after it appears:"
    echo "  DISK_VOLUME=bootfs WIFI_SSID=... WIFI_PASSWORD=... $0 --config-only"
  fi

  diskutil eject "$disk" 2>/dev/null || true
}

config_only() {
  local boot_mount
  if ! boot_mount="$(find_boot_mount)"; then
    echo "Error: No boot volume found. Mount the SD card boot partition first." >&2
    echo "Look for /Volumes/bootfs (or set DISK_VOLUME=...)" >&2
    diskutil list external 2>/dev/null || diskutil list
    exit 1
  fi
  write_boot_config "$boot_mount"
}

main() {
  if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
    usage
    exit 0
  fi

  require_vars

  if [[ "${1:-}" == "--config-only" ]]; then
    config_only
    exit 0
  fi

  if [[ -z "${1:-}" ]]; then
    echo "Error: provide disk device (e.g. /dev/disk4) or --config-only" >&2
    usage
    exit 1
  fi

  local disk="$1"
  if [[ ! -e "$disk" ]]; then
    echo "Error: device not found: $disk" >&2
    diskutil list external 2>/dev/null || diskutil list
    exit 1
  fi

  flash_disk "$disk"
}

main "$@"
