#!/usr/bin/env bash
set -euo pipefail

# Runtime helper used by entrypoint.sh and webui.py.
#   apply-settings.sh credentials <user> <password>
#   apply-settings.sh addkey [user]        (public key read from stdin)
#   apply-settings.sh genkey <name> [comment]

CONFIG_DIR="${CONFIG_DIR:-/config}"
RSYNCD_CONF=/etc/rsync/rsyncd.conf
SSHD_CONF=/etc/ssh/sshd_config
SECRETS_FILE=/etc/rsync/rsyncd.secrets
AUTHORIZED_STORE="$CONFIG_DIR/authorized_keys"
KEYS_DIR="$CONFIG_DIR/keys"
RSYNC_CONFIG_FILE="$CONFIG_DIR/rsync.json"
DEFAULT_USER="${RSYNC_USER:-rsyncuser}"

valid_name() {
    [[ "$1" =~ ^[A-Za-z0-9_.-]+$ ]]
}

get_user() {
    if [ -f "$RSYNC_CONFIG_FILE" ]; then
        local u
        u="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("user",""))' "$RSYNC_CONFIG_FILE" 2>/dev/null || true)"
        if [ -n "$u" ]; then
            printf '%s' "$u"
            return
        fi
    fi
    printf '%s' "$DEFAULT_USER"
}

ensure_user() {
    id -u "$1" >/dev/null 2>&1 || useradd --create-home --shell /bin/bash "$1"
}

add_key_to_user() {
    local user="$1"
    ensure_user "$user"
    local ssh_dir="/home/$user/.ssh"
    mkdir -p "$ssh_dir"
    cat >>"$ssh_dir/authorized_keys"
    chmod 0700 "$ssh_dir"
    chmod 0600 "$ssh_dir/authorized_keys"
    chown -R "$user:$user" "$ssh_dir"
}

patch_line() {
    python3 - "$1" "$2" "$3" <<'PY'
import sys

path, prefix, newline = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    lines = open(path).read().splitlines()
except OSError:
    lines = []
out, found = [], False
for line in lines:
    if line.strip().startswith(prefix):
        out.append(newline)
        found = True
    else:
        out.append(line)
if not found:
    out.append(newline)
open(path, "w").write("\n".join(out) + "\n")
PY
}

persist_credentials() {
    python3 - "$RSYNC_CONFIG_FILE" "$1" "$2" <<'PY'
import json, os, sys

path, user, password = sys.argv[1], sys.argv[2], sys.argv[3]
with open(path, "w") as f:
    json.dump({"user": user, "password": password}, f)
os.chmod(path, 0o600)
PY
}

action="${1:-}"
case "$action" in
    credentials)
        user="${2:-}"
        password="${3:-}"
        valid_name "$user" || { echo "invalid username" >&2; exit 1; }
        [ -n "$password" ] || { echo "password cannot be empty" >&2; exit 1; }
        ensure_user "$user"
        printf '%s:%s\n' "$user" "$password" | chpasswd
        printf '%s:%s\n' "$user" "$password" >"$SECRETS_FILE"
        chmod 0600 "$SECRETS_FILE"
        chown root:root "$SECRETS_FILE"
        patch_line "$RSYNCD_CONF" "auth users" "    auth users = $user"
        patch_line "$SSHD_CONF" "AllowUsers" "AllowUsers $user"
        persist_credentials "$user" "$password"
        echo "credentials updated for $user"
        ;;
    addkey)
        user="${2:-$(get_user)}"
        tmp="$(mktemp)"
        cat >"$tmp"
        [ -s "$tmp" ] || { rm -f "$tmp"; echo "empty public key" >&2; exit 1; }
        cat "$tmp" >>"$AUTHORIZED_STORE"
        chmod 0600 "$AUTHORIZED_STORE"
        cat "$tmp" | add_key_to_user "$user"
        rm -f "$tmp"
        echo "public key added for $user"
        ;;
    genkey)
        user="$(get_user)"
        keyname="${2:-}"
        comment="${3:-$keyname}"
        valid_name "$keyname" || { echo "invalid key name" >&2; exit 1; }
        mkdir -p "$KEYS_DIR"
        keypath="$KEYS_DIR/$keyname"
        if [ -e "$keypath" ] || [ -e "$keypath.pub" ]; then
            echo "key already exists: $keyname" >&2
            exit 1
        fi
        ssh-keygen -q -t ed25519 -N "" -C "$comment" -f "$keypath"
        chmod 0600 "$keypath"
        chmod 0644 "$keypath.pub"
        cat "$keypath.pub" >>"$AUTHORIZED_STORE"
        chmod 0600 "$AUTHORIZED_STORE"
        cat "$keypath.pub" | add_key_to_user "$user"
        echo "generated certificate: $keyname"
        ;;
    *)
        echo "usage: apply-settings.sh {credentials|addkey|genkey} ..." >&2
        exit 1
        ;;
esac
