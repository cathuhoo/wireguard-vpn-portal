import os
import re
import sqlite3
import subprocess
import io
try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib
from datetime import datetime
from email.message import EmailMessage
from email.utils import make_msgid
from pathlib import Path
import smtplib
import socket

from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    send_file,
    send_from_directory,
    session,
    url_for,
)
import qrcode

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DOWNLOAD_DIR = BASE_DIR / "downloads"
CONFIG_DIR = BASE_DIR / "generated_configs"
DB_PATH = DATA_DIR / "vpn_portal.db"
SETTINGS_PATH = Path(os.getenv("APP_CONFIG_FILE", str(BASE_DIR / "config.toml")))

CLIENT_DOWNLOADS = [
    {
        "id": "windows",
        "name": "Windows 客户端",
        "platform": "Windows 10/11",
        "arch": "x64",
        "filename": "wireguard-installer.exe",
        "source_url": "https://download.wireguard.com/windows-client/wireguard-installer.exe",
        "note": "官方安装包",
    },
    {
        "id": "mac_intel",
        "name": "macOS 客户端 (Intel)",
        "platform": "macOS",
        "arch": "Intel",
        "filename": "wireguard-macos-v1.0.16-universal.zip",
        "source_url": "https://github.com/mintc2/wireguard-macos-app/releases/download/v1.0.16/wireguard_1_0_16.zip",
        "note": "GitHub 社区编译版（Universal 包）",
    },
    {
        "id": "mac_arm",
        "name": "macOS 客户端 (Apple Silicon)",
        "platform": "macOS",
        "arch": "ARM64",
        "filename": "wireguard-macos-v1.0.16-universal.zip",
        "source_url": "https://github.com/mintc2/wireguard-macos-app/releases/download/v1.0.16/wireguard_1_0_16.zip",
        "note": "GitHub 社区编译版（Universal 包）",
    },
    {
        "id": "android",
        "name": "Android 客户端",
        "platform": "Android",
        "arch": "通用",
        "filename": "com.wireguard.android-1.0.20260315.apk",
        "source_url": "https://download.wireguard.com/android-client/com.wireguard.android-1.0.20260315.apk",
        "note": "官方 APK 直链",
    },
    {
        "id": "linux",
        "name": "Linux 客户端工具",
        "platform": "Linux",
        "arch": "通用源码包",
        "filename": "wireguard-tools-master.tar.xz",
        "source_url": "https://git.zx2c4.com/wireguard-tools/snapshot/wireguard-tools-master.tar.xz",
        "note": "官方仓库快照（需在 Linux 上安装/编译）",
    },
    {
        "id": "ios",
        "name": "iOS 客户端",
        "platform": "iOS",
        "arch": "通用",
        "filename": None,
        "source_url": "https://itunes.apple.com/us/app/wireguard/id1441195209?ls=1&mt=8",
        "note": "官方 App Store 下载",
    },
]


def load_settings() -> dict:
    if not SETTINGS_PATH.exists():
        return {}
    with open(SETTINGS_PATH, "rb") as f:
        return tomllib.load(f)


SETTINGS = load_settings()


def get_setting(path: str, default=None, env_key: str | None = None):
    if env_key:
        value = os.getenv(env_key)
        if value not in (None, ""):
            return value

    cur = SETTINGS
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


app = Flask(__name__)
app.config["SECRET_KEY"] = get_setting("app.secret_key", "change-this-in-production", env_key="SECRET_KEY")


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")


def get_db():
    if "db" not in g:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS applications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            email TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL,
            approved_at TEXT,
            config_path TEXT,
            message TEXT
        )
        """
    )
    db.commit()


def is_admin_logged_in():
    return session.get("admin_logged_in") is True


def admin_required():
    if not is_admin_logged_in():
        return redirect(url_for("admin_login"))
    return None


def now_str():
    return datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")


def build_client_view():
    items = []
    for item in CLIENT_DOWNLOADS:
        local_exists = False
        local_url = None
        if item["filename"]:
            file_path = DOWNLOAD_DIR / item["filename"]
            local_exists = file_path.exists()
            if local_exists:
                local_url = url_for("download_client", filename=item["filename"])
        items.append(
            {
                **item,
                "local_exists": local_exists,
                "local_url": local_url,
            }
        )
    return items


def provision_wireguard_user(username: str, email: str) -> Path:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    script = BASE_DIR / "scripts" / "provision_wireguard_user.sh"
    if not script.exists():
        raise RuntimeError("缺少脚本 scripts/provision_wireguard_user.sh")

    run_env = build_wireguard_env()

    result = subprocess.run(
        [str(script), username, email, str(CONFIG_DIR)],
        check=True,
        capture_output=True,
        text=True,
        env=run_env,
    )
    output = result.stdout.strip().splitlines()
    if not output:
        raise RuntimeError("开通脚本未返回配置文件路径")
    config_path = Path(output[-1].strip())
    if not config_path.exists():
        raise RuntimeError(f"配置文件不存在: {config_path}")
    return config_path


def build_wireguard_env() -> dict:
    run_env = os.environ.copy()
    provision_mode = get_setting("wireguard.provision_mode", default=None, env_key="WG_PROVISION_MODE")
    if provision_mode in (None, ""):
        # Backward-compatible alias: allow wireguard.mode in config.toml.
        provision_mode = get_setting("wireguard.mode", default=None)
    if provision_mode not in (None, ""):
        run_env["WG_PROVISION_MODE"] = str(provision_mode)

    wg_config_map = {
        "wireguard.interface": "WG_INTERFACE",
        "wireguard.server_public_key": "WG_SERVER_PUBLIC_KEY",
        "wireguard.server_endpoint": "WG_SERVER_ENDPOINT",
        "wireguard.client_dns": "WG_CLIENT_DNS",
        "wireguard.allowed_ips": "WG_ALLOWED_IPS",
        "wireguard.client_network": "WG_CLIENT_NETWORK",
        "wireguard.client_ip_start": "WG_CLIENT_IP_START",
    }
    for config_key, env_key in wg_config_map.items():
        value = get_setting(config_key, default=None, env_key=env_key)
        if value not in (None, ""):
            run_env[env_key] = str(value)
    return run_env


def revoke_wireguard_user(username: str, email: str, config_path: str | None):
    script = BASE_DIR / "scripts" / "revoke_wireguard_user.sh"
    if not script.exists():
        raise RuntimeError("缺少脚本 scripts/revoke_wireguard_user.sh")
    subprocess.run(
        [str(script), username, email, (config_path or "")],
        check=True,
        capture_output=True,
        text=True,
        env=build_wireguard_env(),
    )


def get_application_or_404(app_id: int):
    db = get_db()
    row = db.execute("SELECT * FROM applications WHERE id = ?", (app_id,)).fetchone()
    if row is None:
        abort(404)
    return row


def read_config_text(config_path: str) -> str:
    path = Path(config_path)
    if not path.exists() or not path.is_file():
        raise RuntimeError("配置文件不存在或不可读。")
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def generate_qr_png(data: str) -> io.BytesIO:
    image = qrcode.make(data, box_size=10, border=2)
    buffer = io.BytesIO()
    image.save(buffer)
    buffer.seek(0)
    return buffer


def send_config_email(recipient: str, username: str, config_path: Path):
    smtp_host = get_setting("smtp.host", default=None, env_key="SMTP_HOST")
    smtp_port = int(get_setting("smtp.port", default=587, env_key="SMTP_PORT"))
    smtp_user = get_setting("smtp.username", default=None, env_key="SMTP_USERNAME")
    smtp_pass = get_setting("smtp.password", default=None, env_key="SMTP_PASSWORD")
    sender = get_setting("smtp.sender", default=(smtp_user or ""), env_key="SMTP_SENDER")
    smtp_security = str(get_setting("smtp.security", default="", env_key="SMTP_SECURITY")).strip().lower()
    use_starttls = str(get_setting("smtp.starttls", default=True, env_key="SMTP_STARTTLS")).lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
    if not smtp_security:
        smtp_security = "starttls" if use_starttls else "plain"
    if smtp_security not in {"starttls", "ssl", "plain"}:
        raise RuntimeError("SMTP 配置错误：smtp.security 仅支持 starttls/ssl/plain")
    smtp_timeout = int(get_setting("smtp.timeout_seconds", default=30, env_key="SMTP_TIMEOUT_SECONDS"))
    require_auth = str(get_setting("smtp.require_auth", default=True, env_key="SMTP_REQUIRE_AUTH")).lower() in (
        "1",
        "true",
        "yes",
        "on",
    )

    if not smtp_host or not smtp_user or not smtp_pass or not sender:
        raise RuntimeError("SMTP 配置不完整，请在 config.toml 或环境变量中设置 host/username/password/sender")

    portal_url = str(
        get_setting(
            "portal.public_url",
            default=get_setting("app.public_url", default="http://47.94.130.193:5005"),
        )
    ).rstrip("/")

    msg = EmailMessage()
    msg["Subject"] = f"WireGuard VPN 配置文件 - {username}"
    msg["From"] = sender
    msg["To"] = recipient
    config_text = read_config_text(str(config_path))
    qr_png = generate_qr_png(config_text).getvalue()
    qr_cid = make_msgid()

    msg.set_content(
        "您好，\n\n"
        "您的 WireGuard VPN 账号已开通。\n"
        "请按以下步骤使用：\n"
        f"1) 下载客户端：访问 {portal_url}/\n"
        "2) 导入方式A（推荐）：打开客户端，使用“扫描二维码/Scan QR Code”导入本邮件中的二维码。\n"
        "3) 导入方式B：下载附件中的 .conf 配置文件，在客户端中选择“从文件导入/Import from file”。\n"
        "4) 导入成功后连接 VPN。\n\n"
        "本邮件附件：\n"
        "- WireGuard 配置文件（.conf）\n"
        "- 二维码图片（.png）\n\n"
        "如有问题请联系管理员。\n"
    )
    msg.add_alternative(
        f"""\
<html>
  <body>
    <p>您好，</p>
    <p>您的 WireGuard VPN 账号已开通。</p>
    <p><strong>使用说明：</strong></p>
    <ol>
      <li>下载客户端：访问 <a href="{portal_url}/">{portal_url}/</a></li>
      <li>导入方式 A（推荐）：打开客户端，使用“扫描二维码 / Scan QR Code”导入下方二维码。</li>
      <li>导入方式 B：下载附件中的 <code>.conf</code> 配置文件，在客户端中选择“从文件导入 / Import from file”。</li>
      <li>导入成功后连接 VPN。</li>
    </ol>
    <p>本邮件附件包含：配置文件（<code>.conf</code>）和二维码图片（<code>.png</code>）。</p>
    <p><img src="cid:{qr_cid[1:-1]}" alt="WireGuard 配置二维码" style="max-width:360px;height:auto;" /></p>
    <p>如有问题请联系管理员。</p>
  </body>
</html>
""",
        subtype="html",
    )
    msg.get_payload()[1].add_related(qr_png, maintype="image", subtype="png", cid=qr_cid)

    with open(config_path, "rb") as f:
        content = f.read()

    msg.add_attachment(
        content,
        maintype="application",
        subtype="octet-stream",
        filename=config_path.name,
    )
    msg.add_attachment(
        qr_png,
        maintype="image",
        subtype="png",
        filename=f"{username}-qrcode.png",
    )

    try:
        if smtp_security == "ssl":
            smtp_client = smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=smtp_timeout)
        else:
            smtp_client = smtplib.SMTP(smtp_host, smtp_port, timeout=smtp_timeout)

        with smtp_client as smtp:
            smtp.ehlo()
            if smtp_security == "starttls":
                smtp.starttls()
                smtp.ehlo()
            if require_auth:
                smtp.login(smtp_user, smtp_pass)
            smtp.send_message(msg)
    except smtplib.SMTPServerDisconnected as exc:
        raise RuntimeError(
            f"SMTP 连接被服务器关闭（{smtp_host}:{smtp_port}, security={smtp_security}）。"
            "请检查 security/端口组合与邮箱服务商要求是否一致。"
        ) from exc
    except (smtplib.SMTPException, socket.timeout, OSError) as exc:
        raise RuntimeError(f"SMTP 发送失败：{type(exc).__name__}: {exc}") from exc


@app.before_request
def startup_once():
    init_db()


@app.route("/")
def index():
    return render_template("index.html", clients=build_client_view())


@app.route("/apply", methods=["POST"])
def apply_account():
    username = (request.form.get("username") or "").strip()
    email = (request.form.get("email") or "").strip()

    if not USERNAME_RE.match(username):
        flash("用户名格式无效。仅支持 3-32 位字母、数字、下划线、点和中划线。", "error")
        return redirect(url_for("index"))
    if not EMAIL_RE.match(email):
        flash("邮箱格式无效。", "error")
        return redirect(url_for("index"))

    db = get_db()
    db.execute(
        "INSERT INTO applications (username, email, status, created_at) VALUES (?, ?, 'pending', ?)",
        (username, email, now_str()),
    )
    db.commit()
    flash("申请已提交，管理员审核通过后会将配置文件发到你的邮箱。", "success")
    return redirect(url_for("index"))


@app.route("/downloads/<path:filename>")
def download_client(filename):
    return send_from_directory(DOWNLOAD_DIR, filename, as_attachment=True)


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")

        expected_user = get_setting("admin.username", default="admin", env_key="ADMIN_USERNAME")
        expected_pass = get_setting("admin.password", default="admin123", env_key="ADMIN_PASSWORD")

        if username == expected_user and password == expected_pass:
            session["admin_logged_in"] = True
            return redirect(url_for("admin_dashboard"))
        flash("管理员账号或密码错误。", "error")

    return render_template("admin_login.html")


@app.route("/admin/logout", methods=["POST"])
def admin_logout():
    session.clear()
    return redirect(url_for("admin_login"))


@app.route("/admin")
def admin_dashboard():
    guard = admin_required()
    if guard is not None:
        return guard

    db = get_db()
    rows = db.execute(
        "SELECT * FROM applications ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END, id DESC"
    ).fetchall()
    return render_template("admin_dashboard.html", applications=rows)


@app.route("/admin/applications/<int:app_id>/approve", methods=["POST"])
def approve_application(app_id: int):
    guard = admin_required()
    if guard is not None:
        return guard

    db = get_db()
    row = db.execute("SELECT * FROM applications WHERE id = ?", (app_id,)).fetchone()
    if row is None:
        flash("申请不存在。", "error")
        return redirect(url_for("admin_dashboard"))
    if row["status"] == "approved":
        flash("该申请已批准。", "success")
        return redirect(url_for("admin_dashboard"))

    try:
        config_path = provision_wireguard_user(row["username"], row["email"])
        send_config_email(row["email"], row["username"], config_path)
        db.execute(
            """
            UPDATE applications
            SET status = 'approved', approved_at = ?, config_path = ?, message = ?
            WHERE id = ?
            """,
            (now_str(), str(config_path), "已开通并发送邮件", app_id),
        )
        db.commit()
        flash(f"用户 {row['username']} 已开通并发送配置文件。", "success")
    except Exception as exc:
        db.execute(
            "UPDATE applications SET status = 'failed', message = ? WHERE id = ?",
            (str(exc), app_id),
        )
        db.commit()
        flash(f"处理失败：{exc}", "error")

    return redirect(url_for("admin_dashboard"))


@app.route("/admin/applications/<int:app_id>/download-config")
def download_config(app_id: int):
    guard = admin_required()
    if guard is not None:
        return guard

    row = get_application_or_404(app_id)
    if row["status"] != "approved" or not row["config_path"]:
        flash("仅已批准且配置存在的申请可下载配置文件。", "error")
        return redirect(url_for("admin_dashboard"))

    path = Path(row["config_path"])
    if not path.exists():
        flash("配置文件不存在，请重新批准或检查服务器状态。", "error")
        return redirect(url_for("admin_dashboard"))
    return send_file(path, as_attachment=True, download_name=f"{row['username']}.conf")


@app.route("/admin/applications/<int:app_id>/qrcode")
def view_qrcode(app_id: int):
    guard = admin_required()
    if guard is not None:
        return guard

    row = get_application_or_404(app_id)
    if row["status"] != "approved" or not row["config_path"]:
        flash("仅已批准且配置存在的申请可查看二维码。", "error")
        return redirect(url_for("admin_dashboard"))

    try:
        config_text = read_config_text(row["config_path"])
    except RuntimeError as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin_dashboard"))

    return render_template("admin_qrcode.html", item=row)


@app.route("/admin/applications/<int:app_id>/qrcode.png")
def qrcode_image(app_id: int):
    guard = admin_required()
    if guard is not None:
        return guard

    row = get_application_or_404(app_id)
    if row["status"] != "approved" or not row["config_path"]:
        abort(404)

    config_text = read_config_text(row["config_path"])
    png_data = generate_qr_png(config_text)
    return send_file(png_data, mimetype="image/png")


@app.route("/admin/applications/<int:app_id>/revoke", methods=["POST"])
def revoke_application(app_id: int):
    guard = admin_required()
    if guard is not None:
        return guard

    db = get_db()
    row = get_application_or_404(app_id)
    if row["status"] != "approved":
        flash("仅已批准的申请可以撤销。", "error")
        return redirect(url_for("admin_dashboard"))

    try:
        revoke_wireguard_user(row["username"], row["email"], row["config_path"])
        db.execute(
            "UPDATE applications SET status = 'revoked', message = ? WHERE id = ?",
            ("已撤销客户端配置", app_id),
        )
        db.commit()
        flash(f"用户 {row['username']} 的客户端配置已撤销。", "success")
    except Exception as exc:
        db.execute(
            "UPDATE applications SET message = ? WHERE id = ?",
            (f"撤销失败：{exc}", app_id),
        )
        db.commit()
        flash(f"撤销失败：{exc}", "error")

    return redirect(url_for("admin_dashboard"))


if __name__ == "__main__":
    host = os.getenv("HOST", str(get_setting("app.host", default="0.0.0.0")))
    port = int(os.getenv("PORT", os.getenv("APP_PORT", str(get_setting("app.port", default=5005)))))
    debug = str(get_setting("app.debug", default=False, env_key="APP_DEBUG")).lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
    app.run(host=host, port=port, debug=debug)
