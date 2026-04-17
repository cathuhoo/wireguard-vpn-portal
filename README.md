# WireGuard VPN 申请与发放门户

这是一个可运行的 Web 管理系统，包含：

- 前台：提供 WireGuard 客户端下载入口（Windows、macOS Intel、macOS ARM、Android、Linux、iOS）
- 前台：用户提交用户名和邮箱申请 VPN 账号
- 后台：管理员登录查看申请并审批
- 审批动作：调用服务器开通脚本生成用户配置
- 审批动作：通过邮件将配置文件作为附件发送给用户
- 后台：对已批准用户下载配置、查看导入二维码、撤销客户端配置

## 1. 快速启动

```bash
cd "/Users/duanhx/Documents/New project"
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp config.example.toml config.toml
```

编辑配置文件 `config.toml`（推荐）：

```bash
vim config.toml
```

SMTP 常用配置建议：

- 163 邮箱常见组合：`host = "smtp.163.com"`、`port = 465`、`security = "ssl"`
- 若使用 587 端口，通常应为 `security = "starttls"`
- `username` 一般填写完整邮箱地址；`password` 需使用邮箱 SMTP 授权码（非登录密码）

启动：

```bash
.venv/bin/python app.py
```

访问：

- 前台：`http://127.0.0.1:5005/`
- 后台登录：`http://127.0.0.1:5005/admin/login`

## 2. 下载客户端

已提供下载脚本：

```bash
./scripts/download_clients.sh
```

会下载到 `downloads/`：

- `wireguard-installer.exe`（Windows）
- `wireguard-macos-v1.0.16-universal.zip`（macOS Intel / ARM 通用）
- `com.wireguard.android-1.0.20260315.apk`（Android）
- `wireguard-tools-master.tar.xz`（Linux 客户端工具官方源码快照）

macOS 使用你指定的 GitHub 社区编译版仓库发布包。
iOS 使用官方 App Store 链接（不提供本地镜像）。

## 3. 对接真实 WireGuard 服务器

请修改或直接使用：

- `scripts/provision_wireguard_user.sh`

脚本支持两种模式（可在 `config.toml` 的 `[wireguard]` 中设置）：

- `provision_mode = "demo"`：生成联调用示例配置（默认）
- `provision_mode = "real"`：执行真实开通流程（调用 `wg` 命令并写入接口配置）

真实开通模式核心配置（`config.toml`）：

```bash
provision_mode = "real"
interface = "wg0"
server_public_key = "server-public-key"
server_endpoint = "vpn.example.com:51820"
client_dns = "1.1.1.1"
allowed_ips = "0.0.0.0/0,::/0"
client_network = "10.0.0"
client_ip_start = "10"
```

要求：脚本最后一行必须输出配置文件绝对路径，Web 系统将读取并邮件发送。

## 4. 数据与状态

SQLite 数据库：`data/vpn_portal.db`

申请状态：

- `pending`：待审批
- `approved`：已开通并邮件发送成功
- `failed`：处理失败（会记录失败原因）

## 5. 主要文件

- `app.py`：后端主程序
- `config.toml`：实际运行配置（端口、管理员、SMTP、WireGuard）
- `config.example.toml`：配置模板
- `templates/`：页面模板
- `static/styles.css`：样式
- `scripts/download_clients.sh`：客户端下载脚本
- `scripts/provision_wireguard_user.sh`：用户开通脚本
- `scripts/revoke_wireguard_user.sh`：用户撤销脚本

## 6. 客户端来源说明

当前配置的来源：

- WireGuard 官方安装页：<https://www.wireguard.com/install/>
- Windows 安装程序：<https://download.wireguard.com/windows-client/wireguard-installer.exe>
- Android APK：<https://download.wireguard.com/android-client/com.wireguard.android-1.0.20260315.apk>
- Linux tools 快照：<https://git.zx2c4.com/wireguard-tools/snapshot/wireguard-tools-master.tar.xz>
- iOS App Store：<https://itunes.apple.com/us/app/wireguard/id1441195209?ls=1&mt=8>
- macOS 社区编译版仓库：<https://github.com/mintc2/wireguard-macos-app>
- macOS v1.0.16 下载：<https://github.com/mintc2/wireguard-macos-app/releases/download/v1.0.16/wireguard_1_0_16.zip>
