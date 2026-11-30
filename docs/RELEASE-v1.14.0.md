# mcauto 1.14.0 — 自己会查验新版本，界面开始换成 Rune

**一句话：现在它会自己查验有没有新版本（默认只看不装），界面开始换成 Rune 原生渲染。**

---

## 自动更新

```bash
mcauto upgrade --check      # 只查
mcauto upgrade              # 查 + 下载 + 解包 + 生成替换脚本
mcauto upgrade --force      # 忽略 6 小时缓存重查
```

数据源是本仓库的 Releases。三个接口：

| 接口 | 作用 |
|---|---|
| `GET /api/update` | 读缓存（6 小时），不会每次都打 GitHub |
| `POST /api/update/check` | 强制重查，默认跳过缓存 |
| `POST /api/update/apply` | 下载 + 解包 + 生成替换脚本，**不替换正在运行的目录** |

### 为什么不"一键替自己换掉"

- Windows 上正在运行的 `mcauto.exe` 和工作目录是换不掉的，硬换只会把安装搞成两半；
- 所以下载与解包是一步，替换是另一步：生成 `apply-update.cmd`，等你关掉 mcauto 后双击它。
  脚本先轮询确认进程退出，再把旧目录改名 `.bak`、复制新文件、重新启动；
- 旧版本留在 `mcauto.exe.bak`，出问题手动换回来就行。

### 几个刻意的选择

- **默认只看不装**。服务器管理工具半夜把自己换了，是最难排查的一类事故。
- **缓存 6 小时**。GitHub 未认证请求每小时 60 次，面板一刷新就查会很快撞墙。
- **解包用 `filter="data"`**。升级包是从网上下的，拒绝绝对路径和 `../` 逃逸，这层不能关。
- **大小对不上就重下**，不留半截文件——升级包下坏了的后果比"没升级"严重。
- 仓库里没有更新的 Release 时，它会老实说「已经是最新」或「仓库里还没有发布过版本」。

---

## 界面：换成 Rune（进行中）

启动器与面板客户端改用 [Rune](https://github.com/anomalyco/rune) 原生 GPU 渲染重写。

已完成的第一屏：侧栏服务器列表（含运行状态圆点与 `加载器 · MC · 堆` 摘要）、顶栏
（名称 / 运行中胶囊 / 停止 / 重启）、10 个页签、控制台日志（按时间戳与级别拆开，
WARN 琥珀、ERROR 红、其余次要色）、底部状态栏（端口 / PID / 堆 / 行数）。

数据来自本地面板的 HTTP 接口，2 秒轮询；实测能同时拉到 3 台服务器与 347 行日志。

**其余 9 个页签还在搬**，现在点开会显示"这一页还在搬"。顺序是
控制台 → 服务器列表 → 设置 / 工具 → 其余。

---

## 这一版怎么装

Windows：

1. 解压 `mcauto-offline-1.14.0-windows-x64.zip`
2. 双击 `Setup-Offline.cmd`（或 `.\install-offline.ps1`）
3. 双击 `mcauto.exe`

Linux：

```bash
tar xzf mcauto-offline-1.14.0-linux-x64.tar.gz
cd mcauto-offline-1.14.0-linux-x64
sh install-offline.sh
sh mcauto-launch.sh
```

离线包里带着 JDK 21、CPython 3.12.10（Windows）、28 个 Python 轮子、Paper/Vanilla/Fabric
服务端 jar 与 Modrinth 元数据缓存。

---

## 验证过什么

- `_test_update.py` 28 项全过（全程离线打桩）：版本比较、缓存命中/过期、`force` 绕过、
  404/403 的人话提示、资产挑选与兜底、zip 解包剥目录、替换脚本含等待与 `.bak` 回退。
- 真实查询 GitHub Releases：返回「已经是最新：1.14.0」（线上最新是 v1.8.1）。
- 面板三个接口实测：`GET /api/update` 走缓存（`cached: true`）、`POST /api/update/check`
  跳过缓存、`POST /api/update/apply` 在已是最新时返回 400「已经是最新版本了」。
- Rune 客户端：`MCAUTO_CLIENT_TRACE=1` 启动 7 秒，日志连续打印
  `instances: 3 个` / `logs: 347 行`，说明它在真的轮询本地面板。

## 已知限制

- Rune 客户端只有控制台一页可用，其余页签是占位。
- `apply-update.cmd` 用的是 `robocopy`，Windows 7 以下的 system32 里没有。
- 自动更新目前只能升"整包"，没有增量补丁；317 MB 的包在慢网络上就是 317 MB。
