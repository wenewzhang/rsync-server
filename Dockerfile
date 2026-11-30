FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive \
    RSYNC_USER=rsyncuser \
    RSYNC_MODULE=shared \
    RSYNC_PORT=873 \
    SSH_PORT=2222 \
    WEBUI_PORT=8888 \
    DATA_DIR=/data

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        rsync \
        openssh-server \
        ca-certificates \
        gettext-base \
        python3 \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /etc/rsync /run/sshd /data /var/run/rsync /config/keys \
    && ssh-keygen -A

COPY entrypoint.sh /usr/local/bin/entrypoint.sh
COPY scripts/apply-settings.sh /usr/local/bin/apply-settings.sh
COPY webui.py /usr/local/bin/webui.py
RUN chmod 0755 /usr/local/bin/entrypoint.sh \
        /usr/local/bin/apply-settings.sh \
        /usr/local/bin/webui.py

EXPOSE 873 2222 8888

VOLUME ["/data"]

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
