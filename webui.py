#!/usr/bin/env python3
"""Small dependency-free WebUI for rsync-server.

Features:
  - first-visit admin setup (username + password, salted PBKDF2 hash)
  - login-protected dashboard
  - change rsync access username/password at runtime
  - generate SSH client certificates (ed25519 key pairs) and download them
  - language switch between Chinese and English (persisted in a cookie)
"""

import hashlib
import hmac
import http.cookies
import json
import os
import re
import secrets
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

CONFIG_DIR = os.environ.get("CONFIG_DIR", "/config")
ADMIN_FILE = os.path.join(CONFIG_DIR, "admin.json")
KEYS_DIR = os.path.join(CONFIG_DIR, "keys")
HELPER = os.environ.get("HELPER", "/usr/local/bin/apply-settings.sh")
PORT = int(os.environ.get("WEBUI_PORT", "8888"))
RSYNC_MODULE = os.environ.get("RSYNC_MODULE", "shared")
RSYNC_MODULES = os.environ.get("RSYNC_MODULES", "")
RSYNC_PORT = os.environ.get("RSYNC_PORT", "873")
SSH_PORT = os.environ.get("SSH_PORT", "2222")
DATA_DIR = os.environ.get("DATA_DIR", "/data")

os.makedirs(KEYS_DIR, exist_ok=True)

SESSIONS = {}
NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
SUPPORTED_LANGS = ("zh", "en")

# User-facing strings. "zh" is the fallback for any missing key.
TRANSLATIONS = {
    "zh": {
        "setup_title": "首次设置",
        "setup_intro": "为 WebUI 创建管理员账号，用于登录管理界面。",
        "admin_username": "管理员用户名",
        "admin_password": "管理员密码（至少 6 位）",
        "confirm_password": "确认密码",
        "create_admin": "创建管理员",
        "setup_error": "用户名不能为空，密码至少 6 位且两次输入必须一致",
        "login": "登录",
        "username": "用户名",
        "password": "密码",
        "login_error": "用户名或密码错误",
        "dashboard_title": "rsync-server 管理",
        "logout": "退出登录",
        "credentials": "rsync 访问凭据",
        "current_user": "当前用户名：",
        "credentials_hint": "修改后立即对 rsync daemon 与 SSH 生效。",
        "username_label": "用户名",
        "password_label": "密码",
        "save_apply": "保存并应用",
        "genkey_title": "生成客户端证书（SSH 密钥对）",
        "genkey_hint": (
            "生成 ed25519 密钥对，公钥自动加入该用户的 <code>authorized_keys</code>，"
            "用私钥可通过 rsync over SSH 访问。"
        ),
        "cert_name": "证书名称",
        "comment": "备注（可选）",
        "genkey_btn": "生成证书",
        "key_generated": "证书 <code>{name}</code> 已生成",
        "key_warning": "请妥善保存私钥，它只在此处和容器内 <code>/config/keys</code> 中保存。",
        "private_key": "私钥",
        "download_priv": "下载私钥 (.key)",
        "public_key": "公钥",
        "download_pub": "下载公钥 (.pub)",
        "generated_keys": "已生成的证书",
        "no_keys": "暂无已生成的证书",
        "shared_dirs": "共享目录",
        "modules_hint": "rsync daemon 模块及容器内路径：",
        "sync_title": "用 rsync 来同步共享目录的数据",
        "sync_hint": "在客户端执行以下命令，按提示输入上面设置的密码即可同步：",
        "ssh_hint": "也可通过 SSH（端口 {port}）直接访问容器内路径，例如：",
        "local_dir": "/本地目录/",
        "invalid_credentials": "用户名或密码无效",
        "done": "操作完成",
        "invalid_cert_name": "证书名称无效（仅允许字母、数字、下划线、点与连字符）",
        "key_generated_flash": "证书已生成",
        "genkey_failed": "生成失败",
    },
    "en": {
        "setup_title": "Initial Setup",
        "setup_intro": "Create an admin account for the WebUI to access the management interface.",
        "admin_username": "Admin username",
        "admin_password": "Admin password (at least 6 characters)",
        "confirm_password": "Confirm password",
        "create_admin": "Create admin",
        "setup_error": "Username cannot be empty, password must be at least 6 characters and both entries must match",
        "login": "Log in",
        "username": "Username",
        "password": "Password",
        "login_error": "Invalid username or password",
        "dashboard_title": "rsync-server Admin",
        "logout": "Log out",
        "credentials": "rsync access credentials",
        "current_user": "Current username: ",
        "credentials_hint": "Changes take effect immediately for the rsync daemon and SSH.",
        "username_label": "Username",
        "password_label": "Password",
        "save_apply": "Save and apply",
        "genkey_title": "Generate client certificate (SSH key pair)",
        "genkey_hint": (
            "Generate an ed25519 key pair. The public key is automatically added to the "
            "user's <code>authorized_keys</code>; the private key can be used for rsync over SSH."
        ),
        "cert_name": "Certificate name",
        "comment": "Comment (optional)",
        "genkey_btn": "Generate certificate",
        "key_generated": "Certificate <code>{name}</code> generated",
        "key_warning": (
            "Keep the private key safe — it is only stored here and in "
            "<code>/config/keys</code> inside the container."
        ),
        "private_key": "Private key",
        "download_priv": "Download private key (.key)",
        "public_key": "Public key",
        "download_pub": "Download public key (.pub)",
        "generated_keys": "Generated certificates",
        "no_keys": "No certificates generated yet",
        "shared_dirs": "Shared directories",
        "modules_hint": "rsync daemon modules and their paths inside the container:",
        "sync_title": "Sync data in shared directories with rsync",
        "sync_hint": "Run the following commands on the client and enter the password set above when prompted:",
        "ssh_hint": "You can also access paths inside the container directly over SSH (port {port}), for example:",
        "local_dir": "/local/dir/",
        "invalid_credentials": "Invalid username or password",
        "done": "Operation completed",
        "invalid_cert_name": "Invalid certificate name (only letters, digits, underscores, dots and hyphens are allowed)",
        "key_generated_flash": "Certificate generated",
        "genkey_failed": "Generation failed",
    },
}


def tr(lang, key):
    table = TRANSLATIONS.get(lang) or TRANSLATIONS["zh"]
    return table.get(key, TRANSLATIONS["zh"].get(key, key))


def get_lang(handler):
    jar = http.cookies.SimpleCookie()
    jar.load(handler.headers.get("Cookie", ""))
    morsel = jar.get("webui_lang")
    if morsel and morsel.value in SUPPORTED_LANGS:
        return morsel.value
    return "zh"


def pw_hash(password, salt_hex):
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt_hex), 200000
    ).hex()


def load_admin():
    try:
        with open(ADMIN_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save_admin(username, password):
    salt = secrets.token_hex(16)
    with open(ADMIN_FILE, "w") as f:
        json.dump(
            {"username": username, "salt": salt, "hash": pw_hash(password, salt)}, f
        )
    os.chmod(ADMIN_FILE, 0o600)


def check_admin(username, password):
    data = load_admin()
    if not data:
        return False
    try:
        return (
            hmac.compare_digest(username, data["username"])
            and hmac.compare_digest(pw_hash(password, data["salt"]), data["hash"])
        )
    except (KeyError, ValueError, TypeError):
        return False


def run_helper(*args):
    proc = subprocess.run(
        [HELPER, *args],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    return proc.returncode, proc.stdout.strip()


def esc(value):
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


STYLE = """
<style>
 body{font-family:system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;margin:0;
      background:#f5f6f8;color:#222}
 .wrap{max-width:860px;margin:36px auto;padding:0 16px}
 h1{font-size:22px;margin:0} h2{font-size:17px;margin:0 0 4px}
 h3{font-size:14px}
 .card{background:#fff;border:1px solid #e2e5ea;border-radius:10px;
       padding:20px 24px;margin-bottom:20px;box-shadow:0 1px 2px rgba(0,0,0,.04)}
 label{display:block;font-size:13px;font-weight:600;margin:12px 0 4px}
 input[type=text],input[type=password]{width:100%;box-sizing:border-box;
       padding:9px 11px;border:1px solid #cfd4dc;border-radius:6px;font-size:14px}
 button{margin-top:16px;padding:9px 18px;border:0;border-radius:6px;
       background:#2563eb;color:#fff;font-size:14px;font-weight:600;cursor:pointer}
 button:hover{background:#1d4ed8}
 .msg{padding:10px 14px;border-radius:6px;margin-bottom:16px;font-size:14px}
 .ok{background:#ecfdf5;color:#065f46} .err{background:#fef2f2;color:#991b1b}
 textarea{width:100%;box-sizing:border-box;height:120px;font-family:monospace;
       font-size:12px;padding:10px;border:1px solid #cfd4dc;border-radius:6px;resize:vertical}
 a{color:#2563eb;text-decoration:none} a:hover{text-decoration:underline}
 .top{display:flex;justify-content:space-between;align-items:center}
 code{background:#f0f1f4;padding:2px 6px;border-radius:4px;font-size:13px}
 p{font-size:14px;color:#555}
 li{margin:6px 0}
 .langbar{display:flex;justify-content:flex-end;align-items:center;gap:8px;
       font-size:13px;margin-bottom:14px}
 .langlabel{color:#666}
 .langbar a{color:#2563eb;padding:3px 10px;border-radius:5px;
       border:1px solid #cfd4dc;background:#fff}
 .langbar a.active{background:#2563eb;color:#fff;border-color:#2563eb;font-weight:600}
 .langbar a:hover{text-decoration:none}
</style>
"""


def lang_bar(lang):
    zh_cls = "active" if lang == "zh" else ""
    en_cls = "active" if lang == "en" else ""
    return (
        '<div class=langbar><span class=langlabel>🌐 语言 / Language:</span> '
        f'<a class="{zh_cls}" href="/lang?lang=zh">中文</a>'
        f'<a class="{en_cls}" href="/lang?lang=en">English</a></div>'
    )


def page(title, body, lang="zh"):
    return (
        "<!doctype html><html><head><meta charset=utf-8>"
        "<meta name=viewport content='width=device-width,initial-scale=1'>"
        f"<title>{esc(title)}</title>{STYLE}</head><body><div class=wrap>"
        f"{lang_bar(lang)}{body}</div></body></html>"
    ).encode()


def setup_page(msg="", lang="zh"):
    T = lambda k: tr(lang, k)
    m = f"<div class='msg err'>{esc(msg)}</div>" if msg else ""
    body = f"""
    <div class=card><h1>{T('setup_title')}</h1>
    {m}
    <p>{T('setup_intro')}</p>
    <form method=post action=/setup>
      <label>{T('admin_username')}</label><input type=text name=username required>
      <label>{T('admin_password')}</label>
      <input type=password name=password required minlength=6>
      <label>{T('confirm_password')}</label><input type=password name=confirm required minlength=6>
      <button>{T('create_admin')}</button>
    </form></div>"""
    return page(f"{T('setup_title')} - rsync-server", body, lang)


def login_page(msg="", lang="zh"):
    T = lambda k: tr(lang, k)
    m = f"<div class='msg err'>{esc(msg)}</div>" if msg else ""
    body = f"""
    <div class=card><h1>{T('login')}</h1>{m}
    <form method=post action=/login>
      <label>{T('username')}</label><input type=text name=username required>
      <label>{T('password')}</label><input type=password name=password required>
      <button>{T('login')}</button>
    </form></div>"""
    return page(f"{T('login')} - rsync-server", body, lang)


def current_user():
    cfg = os.path.join(CONFIG_DIR, "rsync.json")
    try:
        with open(cfg) as f:
            return json.load(f).get("user", "")
    except (OSError, ValueError):
        return os.environ.get("RSYNC_USER", "rsyncuser")


def module_list():
    modules = []
    for item in RSYNC_MODULES.split(","):
        item = item.strip()
        if not item or ":" not in item:
            continue
        name, path = (part.strip() for part in item.split(":", 1))
        if NAME_RE.match(name) and path.startswith("/"):
            modules.append((name, path))
    if not modules:
        modules = [(RSYNC_MODULE, DATA_DIR)]
    return modules


def key_list():
    try:
        return [n[:-4] for n in sorted(os.listdir(KEYS_DIR)) if n.endswith(".pub")]
    except OSError:
        return []


def read_key(name, private):
    path = os.path.join(KEYS_DIR, name if private else name + ".pub")
    with open(path) as f:
        return f.read()


def generated_key_block(session, T):
    name = session.pop("show_key", None)
    if not name or not NAME_RE.match(name):
        return ""
    try:
        priv = read_key(name, True)
        pub = read_key(name, False)
    except OSError:
        return ""
    return f"""
      <div style="margin-top:18px;border-top:1px solid #e2e5ea;padding-top:14px">
        <h3>{T('key_generated').format(name=esc(name))}</h3>
        <p>{T('key_warning')}</p>
        <label>{T('private_key')}</label>
        <textarea readonly>{esc(priv)}</textarea>
        <a href="/download?name={esc(name)}&type=priv">{T('download_priv')}</a>
        <label>{T('public_key')}</label>
        <textarea readonly>{esc(pub)}</textarea>
        <a href="/download?name={esc(name)}&type=pub">{T('download_pub')}</a>
      </div>"""


def dashboard(session, flash=None, host="127.0.0.1", lang="zh"):
    T = lambda k: tr(lang, k)
    user = current_user()
    user_esc = esc(user)
    modules = module_list()
    module_items = "".join(
        f"<li><code>{esc(name)}</code> -&gt; <code>{esc(path)}</code></li>"
        for name, path in modules
    )
    commands = "\n".join(
        f"rsync -avz --port {RSYNC_PORT} rsync://{user}@{host}/{name}/ {T('local_dir')}"
        for name, _ in modules
    )
    f = ""
    if flash:
        cls = "ok" if flash[0] else "err"
        f = f"<div class='msg {cls}'>{esc(flash[1])}</div>"

    items = "".join(
        f"<li><code>{esc(n)}</code> — "
        f"<a href='/download?name={esc(n)}&type=priv'>{T('private_key')}</a> · "
        f"<a href='/download?name={esc(n)}&type=pub'>{T('public_key')}</a></li>"
        for n in key_list()
    ) or f"<li>{T('no_keys')}</li>"

    body = f"""
    <div class=top><h1>{T('dashboard_title')}</h1><a href=/logout>{T('logout')}</a></div>
    {f}
    <div class=card>
      <h2>{T('credentials')}</h2>
      <p>{T('current_user')}<code>{user_esc}</code>。{T('credentials_hint')}</p>
      <form method=post action=/credentials>
        <label>{T('username_label')}</label>
        <input type=text name=user value="{user_esc}" required>
        <label>{T('password_label')}</label>
        <input type=password name=password required>
        <button>{T('save_apply')}</button>
      </form>
    </div>
    <div class=card>
      <h2>{T('genkey_title')}</h2>
      <p>{T('genkey_hint')}</p>
      <form method=post action=/genkey>
        <label>{T('cert_name')}</label>
        <input type=text name=name placeholder=rsync-client required>
        <label>{T('comment')}</label>
        <input type=text name=comment placeholder=rsync-client>
        <button>{T('genkey_btn')}</button>
      </form>
      {generated_key_block(session, T)}
      <h3 style="margin-top:22px">{T('generated_keys')}</h3>
      <ul>{items}</ul>
    </div>
    <div class=card>
      <h2>{T('shared_dirs')}</h2>
      <p>{T('modules_hint')}</p>
      <ul>{module_items}</ul>
      <h3 style="margin-top:18px">{T('sync_title')}</h3>
      <p>{T('sync_hint')}</p>
      <textarea readonly style="height:{40 + 20 * len(modules)}px">{esc(commands)}</textarea>
      <p>{T('ssh_hint').format(port=SSH_PORT)}
         <code>rsync -avz -e "ssh -p {SSH_PORT}" {esc(user)}@{esc(host)}:{esc(modules[0][1])}/ {T('local_dir')}</code></p>
    </div>"""
    return page(f"{T('dashboard_title')} - rsync-server", body, lang)


class Handler(BaseHTTPRequestHandler):
    server_version = "rsync-webui/1.0"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, data=b"", ctype="text/html; charset=utf-8", headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if data:
            self.wfile.write(data)

    def _redirect(self, location, cookie=None):
        headers = {"Location": location}
        if cookie:
            headers["Set-Cookie"] = cookie
        self._send(303, headers=headers)

    def _session(self):
        jar = http.cookies.SimpleCookie()
        jar.load(self.headers.get("Cookie", ""))
        morsel = jar.get("webui_session")
        if morsel and morsel.value in SESSIONS:
            return morsel.value, SESSIONS[morsel.value]
        return None, None

    def _request_host(self):
        header = self.headers.get("Host", "")
        hostname = urlparse("//" + header).hostname if header else ""
        hostname = hostname or "127.0.0.1"
        if ":" in hostname and not hostname.startswith("["):
            hostname = f"[{hostname}]"
        return hostname

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        _, session = self._session()
        lang = get_lang(self)

        if path == "/favicon.ico":
            self._send(204)
            return

        if path == "/lang":
            new_lang = parse_qs(parsed.query).get("lang", [""])[0]
            if new_lang not in SUPPORTED_LANGS:
                new_lang = "zh"
            self._redirect(
                "/",
                cookie=(
                    f"webui_lang={new_lang}; Path=/; Max-Age=31536000; SameSite=Lax"
                ),
            )
            return

        if path == "/logout":
            token, _ = self._session()
            if token:
                SESSIONS.pop(token, None)
            self._redirect(
                "/", cookie="webui_session=; Max-Age=0; Path=/; HttpOnly"
            )
            return

        if path == "/download":
            if not session:
                self._redirect("/")
                return
            query = parse_qs(parsed.query)
            name = query.get("name", [""])[0]
            kind = query.get("type", [""])[0]
            if not NAME_RE.match(name) or kind not in ("priv", "pub"):
                self._send(400, b"bad request", ctype="text/plain")
                return
            filename = name if kind == "priv" else name + ".pub"
            path_on_disk = os.path.join(KEYS_DIR, filename)
            try:
                with open(path_on_disk, "rb") as f:
                    data = f.read()
            except OSError:
                self._send(404, b"not found", ctype="text/plain")
                return
            suffix = "key" if kind == "priv" else "pub"
            self._send(
                200,
                data,
                ctype="application/octet-stream",
                headers={
                    "Content-Disposition": f'attachment; filename="{name}.{suffix}"'
                },
            )
            return

        if load_admin() is None:
            self._send(200, setup_page(lang=lang))
            return
        if not session:
            self._send(200, login_page(lang=lang))
            return
        self._send(
            200,
            dashboard(
                session,
                session.pop("flash", None),
                host=self._request_host(),
                lang=lang,
            ),
        )

    def do_POST(self):
        path = urlparse(self.path).path
        lang = get_lang(self)
        length = int(self.headers.get("Content-Length", "0"))
        data = parse_qs(self.rfile.read(length).decode())

        if path == "/setup":
            if load_admin() is not None:
                self._redirect("/")
                return
            username = data.get("username", [""])[0].strip()
            password = data.get("password", [""])[0]
            confirm = data.get("confirm", [""])[0]
            if not username or len(password) < 6 or password != confirm:
                self._send(200, setup_page(tr(lang, "setup_error"), lang))
                return
            save_admin(username, password)
            token = secrets.token_hex(24)
            SESSIONS[token] = {"user": username}
            self._redirect(
                "/", cookie=f"webui_session={token}; Path=/; HttpOnly"
            )
            return

        if path == "/login":
            username = data.get("username", [""])[0].strip()
            password = data.get("password", [""])[0]
            if not check_admin(username, password):
                self._send(200, login_page(tr(lang, "login_error"), lang))
                return
            token = secrets.token_hex(24)
            SESSIONS[token] = {"user": username}
            self._redirect(
                "/", cookie=f"webui_session={token}; Path=/; HttpOnly"
            )
            return

        _, session = self._session()
        if not session:
            self._redirect("/")
            return

        if path == "/credentials":
            user = data.get("user", [""])[0].strip()
            password = data.get("password", [""])[0]
            if not NAME_RE.match(user) or not password:
                session["flash"] = (False, tr(lang, "invalid_credentials"))
            else:
                code, out = run_helper("credentials", user, password)
                session["flash"] = (code == 0, out or tr(lang, "done"))
            self._redirect("/")
            return

        if path == "/genkey":
            name = data.get("name", [""])[0].strip()
            comment = data.get("comment", [""])[0].strip() or name
            if not NAME_RE.match(name):
                session["flash"] = (False, tr(lang, "invalid_cert_name"))
                self._redirect("/")
                return
            code, out = run_helper("genkey", name, comment)
            if code == 0:
                session["show_key"] = name
                session["flash"] = (True, out or tr(lang, "key_generated_flash"))
            else:
                session["flash"] = (False, out or tr(lang, "genkey_failed"))
            self._redirect("/")
            return

        self._redirect("/")


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
