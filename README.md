# clipsync — 云端 AI Agent 与本地电脑剪贴板互通

> 现有的剪贴板同步工具都是两台真电脑之间同步，Linux 端要求有桌面真剪贴板。
> clipsync 解决的是另一件事：**云端 AI Agent（无桌面的 Linux VM）⇄ 本地 Windows 电脑**。
> 云端用虚拟剪贴板目录，Agent 用命令行读写；本地是真剪贴板，复制即同步、粘贴即用。

文字 + 图片，双向同步。端到端 AES-256-GCM 加密，中继只见密文、内存保留最新一条、不落盘。

## 架构

```
Windows 剪贴板 ⇄ client_win.py ──┐
                                 ├─ WebSocket ─ hub.py（自托管中继）
Agent ⇄ clip.py ⇄ client_linux.py┘        ~/.clipsync/ 虚拟剪贴板
```

- 每设备独立 token，可单独吊销；两客户端共享 CLIP_KEY，中继看不到明文
- 防回环：中继不回发来源、内容指纹去重、图片按像素比对（Windows 会重编码 PNG）
- 20 秒 ping、断线自动重连、离线只保留最新一条补发
- 单条上限 8MB；Windows 用 AddClipboardFormatListener 监听，不轮询
- 暂停开关（按 P 或 pause.flag）；带敏感标记的剪贴板自动跳过

## 部署（每人自部署中继，互不共用）

需要一个能跑 WebSocket 的中继点：一台小 VPS，或 Tailscale 组网后中继跑在 VM 上。

1. 生成密钥和两个 token：python -c "import os,base64;print(base64.b64encode(os.urandom(32)).decode())"
2. 中继：CLIP_TOKENS=win:<token1>,muse:<token2> python hub.py（前面加 Caddy/Nginx 提供 wss TLS，不要把明文 ws 暴露公网）
3. 云端 VM：配置 ~/.clipsync/env（CLIP_URL / CLIP_TOKEN / CLIP_KEY），运行 client_linux.py；Agent 用 clip.py get/set、clip.py get-image/set-image 读写
4. Windows：pip install cryptography Pillow pywin32，配置 clipsync-win.env 后运行 python client_win.py（登录会话内；开机自启可用任务计划程序 + pythonw）

## 安全提醒

- 复制密码/密钥前先暂停同步；敏感标记不是所有程序都会打
- 粘贴云端发来的内容到终端前先看一眼，防提示注入写入恶意命令
- token 和 CLIP_KEY 只放本地配置文件，不要提交进仓库

## 文件

- core.py 加密、指纹、防回环、重连
- hub.py WebSocket 中继
- client_win.py Windows 剪贴板监听与读写
- client_linux.py 云端守护进程
- clip.py Agent 命令行读写虚拟剪贴板

MIT License
