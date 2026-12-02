#!/bin/bash
set -euo pipefail

RSYNC_USER="${RSYNC_USER:-rsyncuser}"
RSYNC_PASSWORD="${RSYNC_PASSWORD:-}"
RSYNC_MODULE="${RSYNC_MODULE:-shared}"
RSYNC_PORT="${RSYNC_PORT:-873}"
SSH_PORT="${SSH_PORT:-2222}"
WEBUI_PORT="${WEBUI_PORT:-8888}"
DATA_DIR="${DATA_DIR:-/data}"
PUBLIC_KEY="${PUBLIC_KEY:-}"
AUTHORIZED_KEYS_FILE="${AUTHORIZED_KEYS_FILE:-}"
SSH_PASSWORD_AUTH="${SSH_PASSWORD_AUTH:-no}"
HOSTS_ALLOW="${HOSTS_ALLOW:-*}"
CONFIG_DIR="${CONFIG_DIR:-/config}"

mkdir -p "$CONFIG_DIR/keys"
RSYNC_CONFIG_FILE="$CONFIG_DIR/rsync.json"
if [ -f "$RSYNC_CONFIG_FILE" ]; then
    persisted_user="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("user",""))' "$RSYNC_CONFIG_FILE" 2>/dev/null || true)"
    persisted_password="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("password",""))' "$RSYNC_CONFIG_FILE" 2>/dev/null || true)"
    [ -n "$persisted_user" ] && RSYNC_USER="$persisted_user"
    [ -n "$persisted_password" ] && RSYNC_PASSWORD="$persisted_password"
fi

RSYNCD_UID="${RSYNCD_UID:-$RSYNC_USER}"
RSYNCD_GID="${RSYNCD_GID:-$RSYNC_USER}"

log() {
    echo "[rsync-server] $*"
}

if ! id -u "$RSYNC_USER" >/dev/null 2>&1; then
    log "creating user: $RSYNC_USER"
    useradd --create-home --shell /bin/bash "$RSYNC_USER"
else
    log "user already exists: $RSYNC_USER"
fi

if ! getent group "$RSYNCD_GID" >/dev/null 2>&1; then
    groupadd "$RSYNCD_GID"
fi

if [ -n "$RSYNC_PASSWORD" ]; then
    log "setting password for $RSYNC_USER"
    printf '%s:%s\n' "$RSYNC_USER" "$RSYNC_PASSWORD" | chpasswd
else
    log "RSYNC_PASSWORD not set: password login disabled (public key still works)"
    # Do NOT lock the account. sshd runs with "UsePAM no", and in that mode it
    # rejects *every* authentication method (including public keys) for accounts
    # whose shadow password field starts with '!' — producing:
    #   "User <user> not allowed because account is locked"
    # A literal '*' means "password login impossible, account not locked", so
    # key-based rsync over SSH keeps working while password auth stays off
    # (PasswordAuthentication is already set to no/yes via SSH_PASSWORD_AUTH).
    usermod -p '*' "$RSYNC_USER"
fi

SECRETS_FILE=/etc/rsync/rsyncd.secrets
if [ -n "$RSYNC_PASSWORD" ]; then
    printf '%s:%s\n' "$RSYNC_USER" "$RSYNC_PASSWORD" >"$SECRETS_FILE"
else
    : >"$SECRETS_FILE"
fi
chmod 0600 "$SECRETS_FILE"
chown root:root "$SECRETS_FILE"

SSH_DIR="/home/$RSYNC_USER/.ssh"
mkdir -p "$SSH_DIR"
: >"$SSH_DIR/authorized_keys"

if [ -n "$AUTHORIZED_KEYS_FILE" ] && [ -f "$AUTHORIZED_KEYS_FILE" ]; then
    log "loading public keys from $AUTHORIZED_KEYS_FILE"
    cat "$AUTHORIZED_KEYS_FILE" >>"$SSH_DIR/authorized_keys"
fi

if [ -n "$PUBLIC_KEY" ]; then
    log "loading public key from PUBLIC_KEY"
    printf '%s\n' "$PUBLIC_KEY" >>"$SSH_DIR/authorized_keys"
fi

AUTHORIZED_STORE="$CONFIG_DIR/authorized_keys"
if [ -f "$AUTHORIZED_STORE" ]; then
    log "loading persisted public keys from $AUTHORIZED_STORE"
    cat "$AUTHORIZED_STORE" >>"$SSH_DIR/authorized_keys"
fi

chmod 0700 "$SSH_DIR"
chmod 0600 "$SSH_DIR/authorized_keys"
chown -R "$RSYNC_USER:$RSYNC_USER" "$SSH_DIR"

log "writing /etc/rsync/rsyncd.conf"
MODULE_BLOCKS="$(python3 - "$RSYNC_USER" "$SECRETS_FILE" "$HOSTS_ALLOW" "$RSYNC_MODULE" "$DATA_DIR" <<'PY'
import os
import re
import sys

user, secrets_file, hosts_allow, default_module, default_path = sys.argv[1:6]
name_re = re.compile(r"^[A-Za-z0-9_.-]+$")
spec = os.environ.get("RSYNC_MODULES", "").strip()
modules = []
if spec:
    for item in spec.split(","):
        item = item.strip()
        if not item:
            continue
        if ":" not in item:
            raise SystemExit(f"invalid module {item!r}: expected NAME:PATH")
        name, path = (part.strip() for part in item.split(":", 1))
        if not name_re.match(name) or not path.startswith("/"):
            raise SystemExit(f"invalid module {item!r}: expected NAME:absolute PATH")
        modules.append((name, path))
if not modules:
    modules = [(default_module, default_path)]
if len({name for name, _ in modules}) != len(modules):
    raise SystemExit("duplicate module names in RSYNC_MODULES")

blocks = []
for name, path in modules:
    blocks.append(
        f"[{name}]\n"
        f"    path = {path}\n"
        f"    comment = Read-only shared directory\n"
        f"    read only = yes\n"
        f"    list = yes\n"
        f"    auth users = {user}\n"
        f"    secrets file = {secrets_file}\n"
        f"    hosts allow = {hosts_allow}\n"
    )
print("\n".join(blocks), end="")
PY
)"
cat >/etc/rsync/rsyncd.conf <<EOF
pid file = /var/run/rsync/rsyncd.pid
port = $RSYNC_PORT
address = 0.0.0.0
uid = $RSYNCD_UID
gid = $RSYNCD_GID
use chroot = no
read only = yes
list = yes
max connections = 20
timeout = 300
log file = /dev/stdout

$MODULE_BLOCKS
EOF

log "writing /etc/ssh/sshd_config"
cat >/etc/ssh/sshd_config <<EOF
Port $SSH_PORT
ListenAddress 0.0.0.0
Protocol 2
PermitRootLogin no
PubkeyAuthentication yes
PasswordAuthentication $SSH_PASSWORD_AUTH
KbdInteractiveAuthentication no
UsePAM no
AllowUsers $RSYNC_USER
AllowTcpForwarding no
X11Forwarding no
PermitTunnel no
ClientAliveInterval 60
ClientAliveCountMax 3
Subsystem sftp /usr/lib/openssh/sftp-server
EOF

if [ ! -f /etc/ssh/ssh_host_ed25519_key ]; then
    log "generating SSH host keys"
    ssh-keygen -A
fi

log "starting rsyncd on port $RSYNC_PORT"
rsync --daemon --no-detach --config=/etc/rsync/rsyncd.conf &
RSYNCD_PID=$!

log "starting sshd on port $SSH_PORT"
/usr/sbin/sshd -D -e &
SSHD_PID=$!

log "starting webui on port $WEBUI_PORT"
python3 /usr/local/bin/webui.py &
WEBUI_PID=$!

shutdown() {
    log "shutting down services"
    kill "$RSYNCD_PID" "$SSHD_PID" "$WEBUI_PID" 2>/dev/null || true
    wait "$RSYNCD_PID" "$SSHD_PID" "$WEBUI_PID" 2>/dev/null || true
}
trap shutdown TERM INT

wait -n "$RSYNCD_PID" "$SSHD_PID" "$WEBUI_PID"
shutdown
