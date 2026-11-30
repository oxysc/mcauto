# mcauto 1.21.0 — 一个 exe，先把话说清楚再开界面

## 这一版解决的就是你截图里那三个现象

### 1. "卡在界面、无响应"

原因有两层：拉起 Python 的子进程没加 `CREATE_NO_WINDOW`（多出一个控制台窗口），
而图形栈在远程桌面/Server Core 上可能根本起不来——旧版会一直等第一帧，永远等不到。

现在：

- 子进程用 `CREATE_NO_WINDOW` 启动，**不会再冒出多余的黑色控制台**
- 界面 25 秒没画出第一帧 → 弹框写明"远程桌面没有显卡加速 / 缺桌面体验 / 被安全软件拦了"，
  并给出命令行替代方案，然后退出（退出码 3）

### 2. "自动打开两个窗口"

- 单实例：命名互斥量 `Local\mcauto-client-singleton`，第二个进程立刻退出
- 包里只剩 `mcauto.exe` 一个可执行文件（`launcher.exe` / `rescue` / `client.cmd` 全删）

### 3. "先检测环境再拉起"

开界面之前依次检查，任一条不过就弹人话并退出（退出码 2）：

1. 程序目录能写（不是 Program Files、不是压缩包里直接双击）
2. 包内 `vendor\py\python.exe` 存在（或 `MCAUTO_LAUNCH_PY` 指定）
3. `d3d12.dll` 能加载（远程桌面/精简系统常见缺失）

## 网页面板删除

`webui.py` + `webui_js.py` 共 225 KB 的网页前端已删除，`/` 只回一句说明。
HTTP API 全保留，客户端用它取数据；无桌面服务器仍然可以 `mcauto web --port 8413`。

## 包里的东西

| 文件 | 用途 |
|---|---|
| `mcauto.exe` | 唯一界面：面板 + 一键开服 + 卸载入口 |
| `mcauto.cmd` | 命令行（`mcauto list / start / bench / upgrade ...`） |
| `Setup-Offline.cmd` | 装依赖（包内轮子，不联网） |
| `uninstall.cmd` | 卸载（含 `--purge-data` 选项） |

## 验证过什么

- 在真实离线包里双击 `mcauto.exe`：只有一个 `mcauto` 窗口，无控制台窗口，20 秒内 `/api/system` 返回 200
- 连续启动两次：第二个进程立即退出（单实例生效）
- 把一个没有 `vendor\py` 的目录当包跑：弹框提示"这不是完整的离线包"，退出码 2
- `_verify_memory.py` 150 项全过

## 已知限制

- 远程桌面里如果完全没有 GPU，原生窗口仍然开不起来——但现在会明确告诉你，而不是卡死。
- 自动更新的下载仍可能要走镜像（国内直连 GitHub release 常超时）。
