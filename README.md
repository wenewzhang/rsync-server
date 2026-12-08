# rsync-server (Debian)

基于 Debian 的只读 rsync 服务镜像，同时提供两种访问方式：

- **rsync daemon**（默认 873 端口）：用户名 + 密码认证
- **rsync over SSH**（默认 2222 端口）：SSH 密钥/证书认证（也可选密码认证）

共享目录以 `:ro` 只读方式挂载进容器，且 rsync 配置强制 `read only = yes`，客户端无法写入。

## 目录结构

```
.
├── Dockerfile
├── docker-compose.yml
├── entrypoint.sh
├── webui.py                # WebUI 服务(设置凭据 / 生成证书)
├── .env.example
├── config/                 # 持久化目录(管理员账号、rsync 凭据、证书)，勿提交
├── scripts/
│   ├── gen-key.sh          # 命令行生成客户端密钥对（证书）
│   ├── manage-user.sh      # 命令行运行时管理用户/密码/公钥
│   └── apply-settings.sh   # WebUI 调用的runtime配置助手
└── shared/                 # 放到宿主机的共享目录（只读挂载）
```

## 快速开始

```bash
cp .env.example .env
mkdir -p shared config
# 放入要共享的文件，确保容器内用户可读，例如：
chmod -R a+rX shared

docker compose up -d --build
```

启动后浏览器打开 `http://<主机>:8888` 进入 WebUI（首次访问先创建管理员账号）。

端口映射与只读挂载在 `docker-compose.yml` 中定义：

```yaml
volumes:
  - ./shared:/data:ro
  - ./config:/config
ports:
  - "${RSYNC_PORT:-873}:873"
  - "${SSH_PORT:-2222}:2222"
  - "${WEBUI_PORT:-8888}:8888"
```

## 在 OneNAS Web 界面创建容器

在 OneNAS 的「应用 → 容器」页面手动创建容器：
镜像 `docker.io/wenewboy/rsync-server:latest`(在搜索框里输入wenewboy可以快速找到)，

需要设置环境变量（如 `RSYNC_MODULES`）、容器里的数据集如果是: /jimmyzhang
```
RSYNC_MODULES = jimmyzhang:/jimmyzhang
```
如果有多个,用逗号分开!

端口映射（873 / 2222 / 8888）与卷映射（宿主机共享目录 → 容器内 `/jimmyzhang`，


![在 OneNAS 中创建 rsync-server 容器](images/create-rsync-server-on-onenas.webp)

## 配置

编辑 `.env`：

| 变量 | 说明 | 默认 |
| --- | --- | --- |
| `RSYNC_PORT` | rsync daemon 映射到主机的端口 | 873 |
| `SSH_PORT` | SSH rsync 映射到主机的端口 | 2222 |
| `WEBUI_PORT` | WebUI 管理界面映射到主机的端口 | 8888 |
| `RSYNC_USER` | 访问用户名 | rsyncuser |
| `RSYNC_PASSWORD` | 密码，留空则禁用密码登录（不影响 SSH 密钥登录） | changeit |
| `RSYNC_MODULE` | rsync 模块名（单模块时使用） | shared |
| `RSYNC_MODULES` | 多模块列表，格式 `名称:路径,名称:路径` | 空（回退到 `RSYNC_MODULE`/`DATA_DIR`） |
| `DATA_DIR` | 容器内共享目录 | /data |
| `HOSTS_ALLOW` | 允许的客户端网段 | * |
| `SSH_PASSWORD_AUTH` | 是否允许 SSH 密码登录 | no |
| `PUBLIC_KEY` | 客户端公钥内容（整行） | 空 |
| `AUTHORIZED_KEYS_FILE` | 容器内公钥文件路径（多个公钥） | 空 |

## 多个共享目录（多模块）

在 `.env` 中用 `RSYNC_MODULES` 定义多个只读模块，格式为 `模块名:容器内路径`，逗号分隔：

```env
RSYNC_MODULES=shared:/data,photos:/photos,movies:/movies
```

## 客户端访问

设 `HOST=127.0.0.1`，端口按映射填写。

### 方式一：密码（rsync daemon）

```bash
# 交互式输入密码
rsync -avz --port 873 rsync://rsyncuser@$HOST/shared/ /local/path/

# 使用密码文件（免交互）
echo 'changeit' > /tmp/rsync.pass && chmod 600 /tmp/rsync.pass
rsync -avz --port 873 --password-file=/tmp/rsync.pass \
  rsync://rsyncuser@$HOST/shared/ /local/path/
```

### 方式二：证书（rsync over SSH）

```bash
rsync -avz -e "ssh -p 2222 -i ./keys/rsync-client" \
  rsyncuser@$HOST:/data/ /local/path/
```

### 列出共享模块

```bash
rsync --port 873 rsync://$HOST/
```

## 运行时管理用户

`manage-user.sh` 已挂载到容器 `/usr/local/bin/manage-user.sh`：

```bash
# 修改/新增用户密码
docker exec -it rsync-server /usr/local/bin/manage-user.sh passwd alice

# 为某用户追加公钥（从 stdin 读取）
docker exec -i rsync-server /usr/local/bin/manage-user.sh addkey alice < ./keys/rsync-client.pub
```

> 注意：运行时新增的用户需要相应更新 `/etc/rsync/rsyncd.conf` 的 `auth users` 与
> secrets 文件才会对 rsync daemon 生效；SSH 方式新增用户/公钥可直接生效。
> 持久化配置请优先使用 `.env` 并重建容器。

## 故障排查：SSH 报 "User xxx not allowed because account is locked"

旧版本在 `RSYNC_PASSWORD` 留空时会对账号执行 `passwd -l`。由于 sshd 使用
`UsePAM no`，锁定的账号连公钥认证也会被拒绝，日志表现为：

```
User rsyncuser not allowed because account is locked
Connection closed by invalid user rsyncuser <IP> port <PORT> [preauth]
```

解决办法（任选其一）：

- 升级到本版本并**重建容器**：启动脚本会把无密码账号的 shadow 字段设为 `*`
  （禁止密码登录，但账号未锁定），密钥登录恢复正常。
- 不想重建时，可在容器内直接解锁（无需重启 sshd）：

  ```bash
  docker exec -it rsync-server usermod -p '*' rsyncuser
  ```

- 或者临时给账号设置一个密码（同样会解锁账号；`PasswordAuthentication no` 仍然禁止密码登录）：

  ```bash
  docker exec -it rsync-server /usr/local/bin/manage-user.sh passwd rsyncuser
  ```

## 只读说明

- Docker 层：`./shared:/data:ro` 阻止容器写入宿主机目录。
- 服务层：`rsyncd.conf` 中 `read only = yes`，避免客户端上传覆盖。
- 文件权限：宿主机共享目录需至少对 `RSYNC_USER`（rsync daemon 用 `RSYNCD_UID/GID`，默认同 `RSYNC_USER`）可读。

## 手动构建/运行（不使用 compose）

```bash
docker build -t rsync-server:latest .
docker run -d --name rsync-server \
  -p 873:873 -p 2222:2222 \
  -v "$PWD/shared:/data:ro" \
  --env-file .env \
  rsync-server:latest
```
