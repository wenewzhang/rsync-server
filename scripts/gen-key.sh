#!/usr/bin/env bash
set -euo pipefail

# Usage: ./gen-key.sh [output_dir] [key_name] [comment]
OUT_DIR="${1:-./keys}"
KEY_NAME="${2:-rsync-client}"
COMMENT="${3:-rsync-client}"

mkdir -p "$OUT_DIR"
KEY_PATH="$OUT_DIR/${KEY_NAME}"

if [ -f "$KEY_PATH" ] || [ -f "$KEY_PATH.pub" ]; then
    echo "key already exists: $KEY_PATH" >&2
    exit 1
fi

ssh-keygen -t ed25519 -N "" -C "$COMMENT" -f "$KEY_PATH"
chmod 0600 "$KEY_PATH"
chmod 0644 "$KEY_PATH.pub"

echo
echo "private key: $KEY_PATH"
echo "public key : $KEY_PATH.pub"
echo
echo "set in .env as:"
echo "PUBLIC_KEY=\"$(cat "$KEY_PATH.pub")\""
