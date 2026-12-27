# clipsync 剪贴板互通（文字+图片）

云端 Muse VM ⇄ 本地 Windows，Altare 中继 `wss://jaml1ang.cv/clipsync`。
端到端 AES-256-GCM 加密，中继只见密文、内存保留最新一条、不落盘。
每设备独立 token（win/muse），单条上限 8MB，20 秒 ping，断线自动重连，离线只补发最新一条。

## Windows 端安装（梁总操作）

1. 把 `clipsync/` 文件夹拷到电脑（需要 core.py、client_win.py、clipsync-win.env、requirements.txt）
2. 装依赖：`pip install cryptography Pillow pywin32`
3. 运行：`python client_win.py`（保持窗口开着；必须在登录会话里运行）
4. 之后复制文字/图片自动同步到云端；云端发来的自动进你的剪贴板，直接粘贴
5. 暂停发送：控制台按 P，或在同目录建 `pause.flag` 文件；恢复按 P 或删文件
6. 开机自启（可选）：任务计划程序 → 登录时启动 → `pythonw client_win.py`（工作目录设为 clipsync 文件夹）
   注意 pythonw 无控制台，按 P 暂停不可用，用 pause.flag

安全：复制密码/密钥前先暂停。带敏感标记的剪贴板（密码管理器等）自动跳过，但不是所有程序都打标记。
粘贴云端发来的内容到终端前先看一眼。

## VM 端（LOK1 已配好）

- 配置 `~/.clipsync/env`（600），守护进程 client_linux.py 已运行
- `clip.py set "文字"` 发给 Windows；`clip.py get` 读 Windows 复制的文字
- `clip.py set-image x.png` / `clip.py get-image out.png` 图片

## 中继（Altare 已部署）

- `/root/clipsync/hub.py` 端口 8766，主站 server.py `/clipsync` 转发钩子
- start.sh 已加 start-hub.sh，重启跑 start.sh 一起恢复
- token 在 `/root/clipsync/env`（600），吊销某设备改 token 后重启 hub + 对应客户端
