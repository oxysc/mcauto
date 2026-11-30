# mcauto 1.19.0 — 数据目录能搬、气球能调、Windows 也能跑 Geekbench

## 这一版加的四件事

### 1. 自定义数据目录
`mcauto datadir` 看当前目录，`mcauto datadir D:\mcauto --move` 连数据一起搬过去。
客户端在「设置 → 数据目录」有同样的入口（两个快捷目标 + 当前路径）。

搬的顺序是"先复制、再改指向"，所以中途断电/失败，原目录还是完整的；
`~/.mcauto/location.json` 记录真实位置，删掉它就会退回默认目录（不会删数据）。

### 2. 气球驱动
`mcauto balloon` 会在虚拟机里给出三步：宿主开动态内存 → 客户机把堆切成弹性 → 堆上限压到物理内存 60~70%。
`mcauto balloon --apply` 直接做第二步。

**为什么必须切弹性堆**：气球驱动只回收客户机里"没有人用"的页。
JVM 用 `-Xms == -Xmx` 把堆钉死时，空闲页都算在 JVM 里，气球收不到东西——
所以"堆被钉住"和"气球无效"其实是同一件事的两面。

### 3. Windows 跑 Geekbench
官方 Geekbench 6.7.1 / 5.5.1 的 Windows 包里有命令行，`mcauto geekbench 6` 直接跑并抓分。
Linux 继续走 LeGeekbench（bash 脚本）。两个平台的历史记在同一份 `geekbench.json`。

第一次跑会下 ~200 MB 官方包（放在数据目录的 `cache/geekbench/win6/`）。

### 4. 侧边栏会躲
默认收成 12pt 的边，鼠标移上去滑出、移开收起。侧栏底色更透明、磨砂更重。

## 怎么装

解压 `mcauto-offline-1.19.0-windows-x64.zip`，双击 `Setup-Offline.cmd`，再双击 `mcauto.exe`。
命令行是同一个 exe 的入口：`mcauto.cmd datadir`、`mcauto.cmd balloon`、`mcauto.cmd geekbench 6`。

## 验证过什么

- `mcauto datadir` / `balloon` / `geekbench --json` 三条命令在真机上跑通（本机是裸机，气球会诚实地说"没有意义"）。
- Windows Geekbench 状态接口返回 `engine: geekbench-cli`、两个版本 `ready: false`（还没下），点了才下。
- 客户端九个页签逐个出图；侧栏收起/展开两种状态都截图确认。
- `_verify_memory.py` 全绿（版本 1.19.0）。

## 已知限制

- 面板网页版这一版没加"全部停止/卸载/数据目录"按钮——按需求只做 exe。
- 气球逻辑在真实 VM 上还没验过（本机是裸机）。
