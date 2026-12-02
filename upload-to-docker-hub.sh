#!/usr/bin/env bash
set -e
docker build -t wenewboy/rsync-server:latest .
docker push wenewboy/rsync-server:latest
