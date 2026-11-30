# mcauto 1.17.0 — 一个 exe 就是全部，界面换成液体金属

## 这一版做了什么

**一个入口。** 以前是 `mcauto.exe`（开服窗口）+ `mcauto-client.exe`（面板客户端）两个程序，现在合成一个：
双击 `mcauto.exe`，面板没在跑就先自己跑完八个阶段（检查离线包 → 准备 Python → 装依赖 → 装 mcauto →
准备 Java → 启动面板 → 打开面板 → 释放内存），起来了再把数据灌进侧栏和控制台。原来那个开服窗口
改名 `launcher.exe` 留着——哪天客户端起不来，双击它还能看到阶段回执。

**液体金属。** 按键、选中态、进度条、版本条都换成 `Metal::{Chrome, Gold, Rose, Gunmetal}` 四套八段渐变，
对应你给的那张参考图：亮—暗—亮交替的窄带模拟金属反光面。

**刻度栏。** 宽度 92 → 134（`控…` 这种截断没了），十个选项换成手绘图标，鼠标放上去会放大 1.34 倍、
字重加粗、颜色转亮。

## 修的一个真 bug

成品包里的 CPython 是 embeddable 版，带 `python312._pth`，等于 `-I` 隔离模式：
`PYTHONPATH` 被忽略、cwd 不在 `sys.path` 里，所以 `python.exe -m mcauto.launcher` 会
`ModuleNotFoundError: No module named 'mcauto'`。改成在 `-c` 里 `sys.path.insert(0, dir)` 再
`runpy.run_module('mcauto.launcher')`。

## 怎么用

Windows：解压 → 双击 `mcauto.exe`（第一次会自动装依赖，全程不联网）→ 面板就绪后侧栏出现服务器。
Linux：解压 → `sh install-offline.sh` → `sh mcauto-launch.sh`（终端界面）。

## 已知限制

- 客户端目前只在 Windows 上有原生窗口；Linux 还是终端界面。
- 面板前端（浏览器那套 HTML）还在，客户端只是更顺手的入口，两者连的是同一个后端。
- 液体金属是按几何渐变模拟的，不是真反射；要真反射得等 Rune 支持自定义着色器。
