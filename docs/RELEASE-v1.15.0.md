# mcauto 1.15.0 — 面板有了原生窗口，一键开服用 Rune 重画

**一句话：界面开始从浏览器搬进原生窗口，渲染用的是 Rune（自带 GPU 渲染器）；一键开服那个窗口也一起重画了。**

---

## 一、原生客户端（`mcauto-client.exe`）

面板前端还是同一套 HTTP 接口（`mcauto/web.py` 一行没动），但**不再需要浏览器**：

- 左侧服务器列表（首字母色块 + 运行状态点 + `加载器 · MC 版本 · 堆`）
- 右侧「刻度栏」页签：控制台 / 整合包 / 玩家 / 插件 / 工具 / 托管 / 设置 / 发现 / 任务 / 信息
- 控制台按 `[时间] [线程/级别]: 正文` 拆字段，WARN 琥珀、ERROR 红，等宽 12 号、行高 17
- 顶栏带 停止 / 重启，底部状态栏显示端口、PID、堆、行数

已经做成真页面的：**控制台、设置、工具**。其余七页目前是一句占位文案——按计划一页一页搬，不一次糊上去。

## 二、界面风格（这次的重点）

| 项 | 做法 |
|---|---|
| 刻度栏 | 每行一根 2×9 的刻度线，选中变 2×15 并染强调色；选中行带 6% 白底 pill |
| 苹果感控件 | `continuous_corners()`（squircle 连续圆角）+ 竖向「糖衣」渐变 + 1px 淡描边 + 贴地阴影 |
| 镜面玻璃 | 侧栏与刻度栏用 `backdrop_blur` 真模糊 + 4.5% 白 + 1px 白 7% 描边 |
| 渐变金属 | 顶部 2pt 金属 sheen（暗→高光→亮）、刻度栏底部 3pt 同款 |
| 六套配色 | 镜面 / 极光 / 樱雾 / 森野 / 琥珀 / 石墨，`MCAUTO_CLIENT_PALETTE=樱雾` 切换 |

**顺带修掉一个渲染层的根因**：Rune 的 `Color` 是**线性** sRGB（`rune-core/src/color.rs` 第一行就写着），
把设计稿的 `#0C0D10` 直接当 0..1 用会被再编码一次，整体抬亮一档——这也是之前几版「暗色不暗、玻璃像塑料」的真正原因。
现在按 `s <= 0.04045 ? s/12.92 : ((s+0.055)/1.055)^2.4` 解码，像素实测 `#08090D`，与设计稿一致。

## 三、一键开服窗口也换成了 Rune

原来那个是手写 Win32/GDI（每根渐变要自己逐列 `FillRect`，文字要靠 `DrawTextW`）。
现在同一套 token 画：两张来源卡（离线 / 在线）、八行阶段回执（`✓ ◆ – ✗` + detail）、
底部渐变进度条 + 状态行 + 关闭/开始开服。行为与原版一致，日志仍然落在 `<包>\.mc-tmp\launcher.log`。

## 四、仓库里现在有客户端源码

`client/` 目录：`src/main.rs`（约 1600 行）、`Cargo.toml`、`README.md`、`fetch_rune.py`、`shim/stacker/`。

Rune 是 56 MB 的源码树，**不塞进仓库**；`fetch_rune.py` 按钉死的 rev
（`17d203e4f5263766a4231e181676bd3ada90186e`）走 `api.github.com` 的 git tree +
`raw.githubusercontent.com` 逐文件下载，并用 **git blob sha1** 校验每个文件——
GitHub 的 tar/zip 端点在部分网络下会 `IncompleteRead`，这条是踩过的坑。

`shim/stacker` 是必要的：Rune 的布局引擎 `rune-taffy` 用 `stacker::maybe_grow` 在深递归时扩栈，
而 `stacker` 的 build.rs 要走 cc-rs 编汇编、要求机器上有 MSVC 的 `cl.exe`。没有 MSVC 工具链的机器
（比如靠 xwin + lld-link 的）编译会直接失败，所以换成本地 no-op 实现。

## 五、顺手修的两个上传器 bug

- **Release 标题写死**：`upload.py` 里 `RELEASE_NAME = f"mcauto {TAG} — 开服体检"` 是 1.13 的标题，
  1.14 的 Release 名字跟着错。现在优先取 `docs/RELEASE-v<版本>.md` 的第一行 `# ` 标题。
- **重复上传必然失败**：第二次跑时同名附件已存在，GitHub 回 `422 already_exists`，脚本以失败退出。
  现在先比对线上附件：字节数相同就跳过，不同才删掉重传。

## 六、怎么用

```powershell
# Windows 离线包
Expand-Archive mcauto-offline-1.15.0-windows-x64.zip -DestinationPath C:\mcauto
cd C:\mcauto
.\Setup-Offline.cmd      # 装依赖（全程离线，用包里的轮子）
.\mcauto.exe             # 一键开服（Rune 窗口）
.\client.cmd             # 原生客户端（面板起来之后）
```

```bash
# Linux（无桌面，用终端界面）
tar xzf mcauto-offline-1.15.0-linux-x64.tar.gz
cd mcauto-offline-1.15.0-linux-x64
sh install-offline.sh
sh mcauto-launch.sh --mode offline
```

## 七、验证过什么

- Rune 客户端：真实面板数据下轮询正常（`instances: 2 个`、`logs: 347 行`），
  六套配色各出一张 2360×1520 截图，用 `System.Drawing` 读像素确认底色 `#08090D`
- 一键开服（Rune 版）：跑真实开服流程，八阶段全 ok，面板 8541 起来后 `/api/system` 200
- 自动更新：`mcauto upgrade --check` → 「已经是最新：1.15.0」
- 上传器：`--doctor` 11 项全绿；重复运行不再 422

## 八、已知限制

- 客户端 **7 个页签还是占位**（整合包 / 玩家 / 插件 / 托管 / 发现 / 任务 / 信息）
- Rune 仍是**预发布**框架，接口会变；我们把 rev 钉死在 `client/fetch_rune.py`
- Linux 侧**没有真机**（本机没有发行版、没有 docker），只验证了脚本静态结构 + 平台无关部分
- 客户端目前只连本机（`http://127.0.0.1:8413`），还没有远程连接/多机管理
