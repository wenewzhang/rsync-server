#!/usr/bin/env bash
set -euo pipefail

# Run inside the container, e.g.:
#   docker exec -it rsync-server /usr/local/bin/manage-user.sh passwd alice
#   docker exec -i  rsync-server /usr/local/bin/manage-user.sh addkey alice < id.pub

usage() {
    echo "usage: manage-user.sh {passwd|addkey|list} [username]" >&2
    exit 1
}

[ $# -ge 1 ] || usage
ACTION="$1"
USERNAME="${2:-${RSYNC_USER:-rsyncuser}}"

case "$ACTION" in
    passwd)
        if [ -z "${3:-}" ]; then
            read -rsp "new password for $USERNAME: " PASSWORD
            echo
        else
            PASSWORD="$3"
        fi
        [ -n "$PASSWORD" ] || { echo "password cannot be empty" >&2; exit 1; }
        if ! id -u "$USERNAME" >/dev/null 2>&1; then
            useradd --create-home --shell /bin/bash "$USERNAME"
        fi
        printf '%s:%s\n' "$USERNAME" "$PASSWORD" | chpasswd
        echo "password updated for $USERNAME"
        ;;
    addkey)
        if ! id -u "$USERNAME" >/dev/null 2>&1; then
            useradd --create-home --shell /bin/bash "$USERNAME"
        fi
        SSH_DIR="/home/$USERNAME/.ssh"
        mkdir -p "$SSH_DIR"
        cat >>"$SSH_DIR/authorized_keys"
        chmod 0700 "$SSH_DIR"
        chmod 0600 "$SSH_DIR/authorized_keys"
        chown -R "$USERNAME:$USERNAME" "$SSH_DIR"
        echo "public key added for $USERNAME"
        ;;
    list)
        echo "allowed rsync users:"
        getent passwd | cut -d: -f1 | grep -E "^${USERNAME}$|^${RSYNC_USER:-rsyncuser}$" || true
        ;;
    *)
        usage
        ;;
esac
