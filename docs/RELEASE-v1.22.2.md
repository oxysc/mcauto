# mcauto 1.22.2 — 启动先问方式、没有 GPU 就不给窗口模式、关窗即停服

## 一、每次启动都先问

打开软件 → 覆盖层直接摆在中间：先选「离线 / 在线」，再选「窗口 / 网页 / 终端」，点「开始开服」。
不点就一直等，不会像以前那样"连不上面板就自己跑起来"。

## 二、GPU 渲染能力自动检测

`mcauto/gpu.py` 的判定（宁严勿宽）：

- Windows：能加载 `d3d12.dll`，且 `Win32_VideoController` 里有一块**不是**软件渲染器
  （中英文都认：Basic Render Driver / 基本显示适配器 / Remote Display Adapter / llvmpipe…），
  并且能认出厂商（NVIDIA / AMD / Intel / Arc…）；枚举不到时再退一步查驱动文件
  `nvldumdx.dll` / `atio6axx.dll` / `igc64.dll`
- Linux：存在 `/dev/dri/renderD*` 渲染节点
- 判定结果通过 `GET /api/gpu` 给客户端

没有 GPU 时：**「窗口」卡片不显示**，下面多一条说明写明原因，
`mcauto.launcher --mode window` 也会自动降级成网页模式。

## 三、关窗即停服

窗口关闭 → `POST /api/stop-all`（停掉所有服务器 + 托管守护暂停）→ `POST /api/shutdown`
（面板退出）→ 窗口消失。这样不会再出现"窗口关了，java 还在后台跑"。
