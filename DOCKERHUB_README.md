# rsync-server

[![Docker Pulls](https://img.shields.io/docker/pulls/wenewboy/rsync-server)](https://hub.docker.com/r/wenewboy/rsync-server)
[![Image Size](https://img.shields.io/docker/image-size/wenewboy/rsync-server/latest)](https://hub.docker.com/r/wenewboy/rsync-server/tags)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](https://opensource.org/licenses/MIT)

基于 Debian 的**只读 rsync 服务**镜像，同时提供 rsync daemon 与 rsync over SSH 两种访问方式，并附带 WebUI 管理界面。共享目录以只读方式挂载，配置层面也强制 `read only = yes`，客户端无法写入或覆盖文件。

## 特性

- 双协议访问：rsync daemon（873，用户名/密码）与 rsync over SSH（2222，密钥/证书认证）
- 只读保障：容器内 `:ro` 挂载 + `rsyncd.conf` 中 `read only = yes`
- WebUI 管理：浏览器设置 rsync 凭据、生成 ed25519 客户端证书，无需重建容器
- 多模块支持：可同时共享多个只读目录
- 配置持久化：账号、凭据、证书保存在挂载的 `/config` 目录

## 快速开始

使用 `docker run`：

```bash
docker run -d --name rsync-server \
  -p 873:873 -p 2222:2222 -p 8888:8888 \
  -v "$PWD/shared:/data:ro" \
  -v "$PWD/config:/config" \
  --env-file .env \
  wenewboy/rsync-server:latest
```

或使用 `docker-compose.yml`：

```yaml
services:
  rsync-server:
    image: wenewboy/rsync-server:latest
    container_name: rsync-server
    restart: unless-stopped
    env_file:
      - .env
    volumes:
      - ./shared:/data:ro
      - ./config:/config
    ports:
      - "873:873"
      - "2222:2222"
      - "8888:8888"
```

启动后访问 `http://<主机>:8888`，首次进入需创建管理员账号。

## 端口

| 端口 | 说明 |
| --- | --- |
| 873 | rsync daemon（密码认证） |
| 2222 | rsync over SSH（密钥认证） |
| 8888 | WebUI 管理界面 |

## 环境变量

复制到本地作为 `.env` 后按需修改：

```env
RSYNC_PORT=873
SSH_PORT=2222
WEBUI_PORT=8888
RSYNC_USER=rsyncuser
RSYNC_PASSWORD=changeit
RSYNC_MODULE=shared
DATA_DIR=/data
HOSTS_ALLOW=*
SSH_PASSWORD_AUTH=no
PUBLIC_KEY=
```

| 变量 | 说明 | 默认值 |
| --- | --- | --- |
| `RSYNC_PORT` | rsync daemon 端口 | 873 |
| `SSH_PORT` | SSH rsync 端口 | 2222 |
| `WEBUI_PORT` | WebUI 端口 | 8888 |
| `RSYNC_USER` | 访问用户名 | rsyncuser |
| `RSYNC_PASSWORD` | 密码，留空禁用密码登录 | changeit |
| `RSYNC_MODULE` | rsync 模块名（单模块） | shared |
| `RSYNC_MODULES` | 多模块，格式 `名称:路径,名称:路径` | 空 |
| `DATA_DIR` | 容器内共享目录 | /data |
| `HOSTS_ALLOW` | 允许的客户端网段 | `*` |
| `SSH_PASSWORD_AUTH` | 是否允许 SSH 密码登录 | no |
| `PUBLIC_KEY` | 客户端公钥（整行） | 空 |
| `AUTHORIZED_KEYS_FILE` | 容器内公钥文件（多公钥） | 空 |

多模块示例：

```env
RSYNC_MODULES=shared:/data,photos:/photos,movies:/movies
```

并在 compose 中增加对应的 `:ro` 挂载，例如 `./photos:/photos:ro`。

## 客户端使用

密码方式（rsync daemon）：

```bash
echo 'changeit' > /tmp/rsync.pass && chmod 600 /tmp/rsync.pass
rsync -avz --port 873 --password-file=/tmp/rsync.pass \
  rsync://rsyncuser@HOST/shared/ /local/path/
```

证书方式（rsync over SSH）：

```bash
rsync -avz -e "ssh -p 2222 -i ./keys/rsync-client" \
  rsyncuser@HOST:/data/ /local/path/
```

列出模块：

```bash
rsync --port 873 rsync://HOST/
```
挂载卷不会自动生成 rsync 模块；模块由启动时的 RSYNC_MODULES 环境变量生成，默认只有 shared:/data（entrypoint.sh:86-107）。
重建容器时加上（路径填容器内路径 /photos）：
```
docker run -d ... \
  -e RSYNC_MODULES=shared:/data,photos:/photos \
  -v /Photos:/photos:ro \
  wenewboy/rsync-server:latest
'''
