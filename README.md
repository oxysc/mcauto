# mcauto

**Minecraft 开服自动化：一个 exe 双击起来，剩下的交给它。**

> 第一次用？看 [上手教程](docs/GUIDE.md)：Windows/Linux 单文件、端口怎么放开、朋友怎么连、怎么升级。

自己拼整合包、写启动参数、配 `server.properties`、盯着日志、手动存盘、崩了手动重启、备份忘做三天 —— 这些事都该由工具干。mcauto 把整条链子收进一个原生窗口：从 Modrinth 一键装服务端整合包，到崩了自动拉起来，到起不来的时候告诉你为什么。

原生 exe（Rust + Rune，零 Python 依赖），Linux VPS 走同一套 Python 内核的命令行。

![控制台](docs/images/console.png)

<table>
<tr>
<td width="50%"><img src="docs/images/tools.png"></td>
<td width="50%"><img src="docs/images/settings.png"></td>
</tr>
<tr>
<td><sub>工具：磁盘去向、端口占用、内存账本、开服体检、启动报错审计、跑分</sub></td>
<td><sub>设置：实例设置、服务器属性、自动更新、数据目录、卸载</sub></td>
</tr>
</table>

## 目录

- [30 秒上手](#30-秒上手)
- [完整上手教程](docs/GUIDE.md)
- [界面一览](#界面一览)
- [网页版：同一套设计语言](#网页版同一套设计语言)
- [一键开服](#一键开服双击一个-exe-就开起来)
- [多连接下载](#多连接下载)
- [上传压缩包转服务端（实验性）](#上传压缩包转服务端实验性)
- [一键远端开服（发给别人用）](#一键远端开服发给别人用)
- [起不来的时候，它告诉你怎么回事](#起不来的时候它告诉你怎么回事)
- [开服体检](#开服体检先说清楚为什么开不起来)
- [跑分](#跑分在一个一次性世界里量不碰你的存档)
- [内存：堆与气球](#内存堆钉在哪气球能收多少)
- [托管](#托管崩了自己起到点自己备份)
- [公网：云服务器 / 自己电脑](#公网云服务器--自己电脑一键穿透)
- [Windows Server / VPS 部署](#windows-server--vps-部署)
- [命令一览](#命令一览)
- [自动更新](#自己会查验新版本)
- [它是怎么工作的](#它是怎么工作的)
- [已知限制](#已知限制)

## 30 秒上手

**Windows（推荐）**

```
双击 mcauto-1.22.5-onefile.exe     ← 就这一步。检测 → 装依赖 → 装 Java → 起面板 → 开浏览器
```

要装到没有网络的环境，用离线包：解压 `mcauto-offline-1.22.5-windows-x64.zip` →
`Setup-Offline.cmd`（全程 `--no-index`，不联网）→ `mcauto.exe`。

**Linux VPS**

```bash
chmod +x mcauto-1.22.5-linux-x86_64
./mcauto-1.22.5-linux-x86_64        # 首跑解压 + 建 venv，然后给文字菜单
```

菜单和 Windows 一致：`1 窗口 / 2 网页 / 3 终端 / 4 只检测环境 / q 退出`，
没有终端（systemd、nohup）时默认走网页模式；`--check` 只体检不起服务。

要装成系统服务就用离线包：

```bash
tar xf mcauto-offline-1.22.5-linux-x64.tar.gz
cd mcauto-offline-1.22.5-linux-x64 && sh install-offline.sh
sh mcauto-launch.sh          # 终端界面：↑↓ 选离线/在线，Enter 开服
```

**只要命令**

```bash
mcauto install <modrinth-slug> --name 我的服   # 装一个服务端整合包
mcauto start 我的服 && mcauto logs 我的服 -f    # 起服并跟日志
```

## 界面一览

右侧是刻度栏（鼠标移过去才有侧边栏，平时只留一条 12pt 的边，把宽度让给控制台）。

<table>
<tr>
<td width="50%"><img src="docs/images/pack.png"></td>
<td width="50%"><img src="docs/images/players.png"></td>
</tr>
<tr>
<td><sub>整合包：版本、更新提示、模组清单（34 个 · 181 MB）</sub></td>
<td><sub>玩家：在线列表、白名单、管理员</sub></td>
</tr>
<tr>
<td><img src="docs/images/plugins.png"></td>
<td><img src="docs/images/host.png"></td>
</tr>
<tr>
<td><sub>插件：按服务端类型给推荐组（Fabric 会直说装不了 Bukkit 插件）</sub></td>
<td><sub>托管：守护进程状态、备份、重启策略、定时命令、托管日志</sub></td>
</tr>
<tr>
<td><img src="docs/images/discover.png"></td>
<td><img src="docs/images/sidebar.png"></td>
</tr>
<tr>
<td><sub>发现：两万多个服务端整合包，按下载量</sub></td>
<td><sub>侧边栏收起时的样子（左边那条带三点的边）</sub></td>
</tr>
</table>

## 网页版：同一套设计语言

面板就是一套 H5：`mcauto web --port 8413`，或者双击起完自动打开。配色、圆角、字号、按钮
尺寸和原生客户端是同一份令牌（`shared/theme.json` → `--p-*`），六套配色（镜面 / 极光 / 樱雾 /
森野 / 琥珀 / 石墨）两边一一对应。

宽屏下左右两条侧栏常驻（236px + 134px）：左边是实例列表，右边是页签——平时只有图标，
鼠标放上去才放大并从右侧浮出名字。滚动时卡片会轻微放大上浮，顶部指标卡滚出视口时缩小淡出
（`prefers-reduced-motion` 下全部关掉）。

![网页版首页](docs/images/home-sections.png)

## 一键开服：双击一个 exe 就开起来

![一键开服](docs/images/launch.png)

八个阶段每一步都有回执，不是一句"正在启动"：

```
✓ 检查离线包      vendor · jar 3 · 轮子 28 · JDK 1
✓ 准备 Python     3.12.10（包内自带）
✓ 安装面板依赖    用包里的轮子装好了，全程没联网
· 安装 mcauto     已经是 1.22.5，跳过
✓ 准备 Java       Java 21 · jdk-21.0.13.1+2
✓ 启动面板        http://127.0.0.1:8413/ 已就绪
✓ 打开面板
✓ 释放内存        启动器本身只占 12 MB，工作集已还给系统
```

来源两张卡片：**离线**（只用包里带的东西）或**在线**（JDK / jar 走 CERNET → 清华 → 南大 → 华为 → 官方兜底）。

起不来就红着一张卡片停在那，把失败阶段和原因写清楚，日志留在 `<包目录>\.mc-tmp\launcher.log`。

## 起不来的时候，它告诉你怎么回事

启动日志里出现下面任何一条，它都会翻成人话 + 解决步骤（面板「工具 → 启动过程有没有报错」，或 `mcauto audit <名字>`）：

| 日志里长这样 | 它会说 |
|---|---|
| `Too small maximum heap` | 堆内存写错单位了（裸数字按 MB 算），改成 `6G` 或 `6144` |
| `Initial heap size set to a larger value` | JVM 参数里手写了 `-Xms` 跟堆设置打架，按堆内存统一处理 |
| `Unrecognized VM option` | 某个 JVM 参数这台 JDK 不认，可以一键恢复内置那套 Aikar 参数 |
| `You need to agree to the EULA` | 没同意 EULA |
| `Failed to bind to port` | 端口被占了，换个空闲的 |
| `Unable to access jarfile` | 启动用的 jar 不见了 |
| `No space left on device` | 磁盘满了（附去向统计） |
| `Out of memory: Kill process` | 被系统 OOM 杀了，堆要调小或机器要加内存 |
| `Incompatible mods found!` | 模组版本不兼容，列出缺的那个 |
| `Region file ... is invalid` | 存档区块坏了，从备份里挑一份 |

不是只报第一个：整段日志扫一遍，能修的给「一键修」，不能修的给命令。

## 开服体检：先说清楚为什么开不起来

四组检查（启动 / 连通 / 性能 / 内容），评分 = `100 - 错误×25 - 告警×7`：

- **启动**：jar 在不在、EULA、Java 版本匹配、堆内存合理、日志里有没有致命行
- **连通**：端口有没有监听、`server-ip` 有没有绑错、RCON 开没开、公网能不能穿、正版验证开没开
- **性能**：视距与核数、模拟距离、堆大小、JVM 参数是不是那套 Aikar、`sync-chunk-writes`
- **内容**：备份有几份/多久前、插件与 mod 是否匹配服务端类型、`max-tick-time` 会不会误杀

每条都写「为什么」和「怎么改」，能自动修的点一下就改（改的都是确定性操作，绝不碰存档）。

## 跑分：在一个一次性世界里量，不碰你的存档

`mcauto bench <名字>`（面板在「工具 → 跑分」）：停服 → 备份配置 → 指向临时世界 `mcauto-bench-<时间>` → 冷启动 / 空载 / 刷 2400 个实体 / 存盘 → 删临时世界、还原配置。

**看 MSPT，不看 TPS**：TPS 被原版钳在 20，1.5 和 19.5 都显示 20.0。

| 指标 | 参考值 | 权重 |
|---|---|---|
| 冷启动 | 9.0 s | 25% |
| 空载 MSPT | 1.0 ms | 25% |
| 2400 实体 MSPT | 16.0 ms | 35% |
| 存盘 | 80 ms | 15% |

分数只适合**同一台机器改完配置前后对比**，跨机器没意义（后者光大整合包就要 40 秒）。

服务器 CPU 还能跑 Geekbench：Windows 用官方 Geekbench CLI（`mcauto geekbench 6`），Linux 走 [LeGeekbench](https://github.com/itbulu/LeGeekbench) 脚本，两边历史成绩存在同一份 `geekbench.json`。

## 内存：堆钉在哪、气球能收多少

```
已用堆  518 MB     堆上限 5.0 GB     进程 RSS 5.6 GB     堆模式 pinned
· 堆被钉在 5120 MB（-Xms == -Xmx），内存不会还回系统
· 堆只用到 10%，配得偏大
```

两种堆模式：

- **pinned**（`-Xms == -Xmx`）：TPS 稳，但内存一旦占上就不还
- **elastic**（`-Xms` 25% + `SoftMaxHeapSize`）：空闲时能还给系统，代价是负载上来时要重新扩堆

实测 5 GB 堆：pinned 提交 5120 MB / RSS 5693 MB → elastic 提交 1280 MB / RSS 1609 MB。

**气球驱动（虚拟机省内存）**：`mcauto balloon` 给三步 —— 宿主开动态内存、客户机把堆切成弹性、堆上限压到物理内存 60%~70%。关键因果链：气球只回收"客户机里没人用的页"，JVM 用 `-Xms == -Xmx` 钉满时空闲页都在 JVM 手里，气球什么也收不到。所以「堆被钉住」和「气球无效」是同一件事的两面。

## 托管：崩了自己起、到点自己备份

- **崩溃自动重启**：只认"意外退出"（手动停的不拉起），重启间隔递增，**1 小时内最多 N 次**，到上限就写下诊断并停手，不再刷屏
- **定时重启/备份**：提前公告、RCON `save-off` → `save-all flush` → 打 zip → `save-on`（热备不卡服），按份数保留
- **定时命令**：`08:30 = say 早上好` 这种，每天一次
- **内存看门狗**：超过阈值先重力回收，还不行就重启
- **全部停止**：顶栏一个按钮，连托管一起暂停，把所有 java 进程按"命令行里含本机数据目录"清干净（别人的 java 一概不碰）

## 命令一览

| 命令 | 干什么 |
|---|---|
| `mcauto install <slug>` | 从 Modrinth 装服务端整合包 |
| `mcauto server --kind paper --mc 1.21.1` | 开一个纯净服（paper / purpur / vanilla） |
| `mcauto start/stop/restart/list` | 日常操作 |
| `mcauto logs <名字> -f` | 跟日志 |
| `mcauto cmd <名字> "say hi"` | 走 RCON 发命令 |
| `mcauto bench <名字>` | 一次性世界跑分 |
| `mcauto geekbench [5\|6]` | 机器跑分（Windows 官方 CLI / Linux LeGeekbench） |
| `mcauto diagnose <名字> [--fix]` | 开服体检 |
| `mcauto audit <名字>` | 扫日志里的报错并给解法 |
| `mcauto memory [--elastic]` | 内存账本 / 切堆模式 |
| `mcauto balloon [--apply]` | 气球驱动清单 / 切弹性堆 |
| `mcauto datadir [路径] --move` | 看/换数据目录（连数据一起搬） |
| `mcauto host run` | 只跑托管守护进程（生产环境推荐） |
| `mcauto web --port 8413` | 网页面板（给不想开图形界面的机器） |
| `mcauto upgrade` | 查新版本（默认只提示，不自动换包） |
| `mcauto uninstall [--purge-data]` | 卸载（写脚本，退出后自己删） |

## 多连接下载

一个 52 MB 的 Paper 从海外源下来，单条 TCP 在丢包 25% 的线路上只有 150 KB/s，20 分钟才下完。
`http.download()` 现在会先探 `Content-Length` + `Accept-Ranges`（HEAD，不行再用
`Range: bytes=0-0` 看 206），能切就切成 N 段并发拉：

- 每段写 `<文件>.parts/NNN.part`，断了能续；最后按顺序拼成 `<文件>.part` 再走原来的
  大小 / sha1 / sha512 校验
- 线程数 `MCAUTO_DL_THREADS`（默认 8，1–16）；小于 2 MB 或服务器不支持 Range 时自动单连接
- 任何一段失败就整体退回单连接，并清理半成品

同一个 52.3 MB 的文件：单连接 15.8 s（3.31 MB/s）→ 8 线程 7.6 s（6.84 MB/s）；
16 路并发在跨境慢链路上能把 150 KB/s 拉到约 3 MB/s。

## 上传压缩包转服务端（实验性）

手头已经有整合包了（别人给的 `.zip`、Modrinth 的 `.mrpack`、客户端整合包都行），
不用再装一遍：新建服务器时选**上传压缩包**，把文件拖进去，它拆开看一下再决定怎么装。

![上传压缩包](docs/images/upload.png)

它会做的事：

- **认格式**：`modrinth.index.json` → 整合包；`manifest.json` → CurseForge；`mmc-pack.json` → Prism；
  `eula.txt` / `server.properties` 在根上 → 服务端包。认出来就按装载器装（fabric / forge / neoforge / quilt / paper）。
- **分 mod**：读每个 jar 的 `fabric.mod.json`（`"environment": "client"`）、`META-INF/neoforge.mods.toml`
  （`clientSideOnly = true`），再退回文件名特征。客户端专用的（sodium / iris / optifine / xaero / journeymap …）
  留在客户端，不进服务端。
- **认目录**：`mods/` 全递归（子目录也算）；`config` `defaultconfigs` `kubejs` `scripts` `datapacks`
  `structures` `world` `serverconfig` `global_packs` 保留；`resourcepacks` `shaderpacks` `screenshots`
  `logs` `crash-reports` `options.txt` `servers.dat` `usercache.json` 丢掉。
- **摊平打包器目录**：`overrides/` `client-overrides/` `server-overrides/` `extra/` `objects/`
  这些是打包器塞自定义内容的地方，先摊平再分类——很多整合包的东西就在这儿，不在 `mods/` 里。
- **认存档**：`saves/` 搬到 `world/`（默认不搬，勾了才搬）。

转换完给一份报告：装了多少个服务端 mod、剔了多少个客户端 mod（带原因）、保留了哪些目录、
搬了哪个存档、有没有拿不准的。拿不准的会写进「需要人工复核」，第一次启动前先看一眼日志。

> 这是实验性功能。模组生态里没有标准，任何自动分类都会有漏网的——转换结果永远要在
> 第一次启动后确认一遍。

## 一键远端开服（发给别人用）

`remote-shortcuts/_bootstrap.ps1` 能把整套流程压成一个自包含的 `.cmd`：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\_bootstrap.ps1 `
  -ServerHost zjl.rainplay.cn -SshPort 43622 -McAddr zjl.rainplay.cn:29250
```

它做五件事：配免密（只输一次密码）→ 起 SSH 隧道 → 连面板 → 没实例就装、有实例就启 →
在桌面落三个快捷方式（面板 / 远程桌面 / Minecraft 直连）。换别人的机器只要改参数。

## 自己会查验新版本

- 数据源固定是 `woduofen-cloud/mcauto` 的 **GitHub Releases 最新版**（`/releases/latest`，
  6 小时缓存，不挡首屏）
- 资产按命名约定挑：Windows 是 `mcauto-offline-<版本>-windows-x64.zip`，Linux 是
  `mcauto-offline-<版本>-linux-x64.tar.gz`；挑不到再退回名字里带平台关键字的任意包
- GitHub 给了 `digest`（sha256）就跟着校验，老 release 没有就明说"这版没摘要"

- 客户端「设置 → 关于与更新」里能看当前/最新/更新说明，点「检查更新」「下载并准备安装」
- 下载到 `.mcauto-update/`，并在包目录写 `apply-update.cmd` —— **关掉 mcauto 后双击它**完成替换（Windows 换不掉正在运行的 exe）
- 策略 `auto_update`：`off` 不查 / `notify` 只提示（默认）/ `download` 顺手下好

## 公网：云服务器 / 自己电脑，一键穿透

面板「公网」页先把机器分层（自己电脑 / 云服务器），再给六种方案，每种都写清"免费额度 / 延迟 / 玩家长什么样 / 你要做什么"：

| 方案 | 适合 | 玩家要不要装东西 |
|---|---|---|
| 直接公网直连 | 有公网 IP 的云服务器 | 不用 |
| playit.gg | 家里开服、没有公网 IP | 不用（直连 `xxx.playit.gg`） |
| frp（自己的云服务器中转） | 手上已经有一台 VPS | 不用 |
| ngrok | 临时拉朋友进来 | 不用 |
| Cloudflare Tunnel | 域名托管在 Cloudflare | 要装 `cloudflared` |
| Tailscale | 只给熟人开的小服 | 要装 Tailscale |
| 只开内网 | 宿舍/家里同路由器 | 不用，连内网 IP |

"穿透"只是个开始：面板还会告诉你公网出口 IP、端口有没有真的通（它自己从公网回连一次）。

## Windows Server / VPS 部署

包里带 `deploy/win/` 与 `deploy/`（Linux）两套脚本，都是幂等的：

```
install.ps1          装 Python / venv / Java，调参数，写托管策略，加防火墙，注册开机自启
Setup-Mcauto.cmd     给不想开 PowerShell 的人：双击就好
```

Linux 侧是 `install.sh` + `mcauto@.service` + `mcauto-update@.timer`：

```bash
sudo ./install.sh                       # 装到 /opt/mcauto，注册 systemd 单元
sudo systemctl enable --now mcauto@我的服
```

生产环境建议只跑托管、不开图形界面：`mcauto host run`（不占桌面、日志在一处、崩了 systemd 拉起来）。

## 它是怎么工作的

```
整合包 / 服务端 jar ─► manager.Instance ─► java 进程（数据目录/<名字>）
                          │                    │
                          ├─ rcon        命令、save-all、TPS
                          ├─ backup      热备 zip
                          ├─ host        守护进程（崩溃重启、定时重启、看门狗）
                          └─ crash       日志审计 → 诊断 → 一键修
```

- **没有数据库**：一台服务器 = 数据目录下一个文件夹 + `mcauto.json`
- **没有守护进程依赖**：托管就是面板自己（或 `mcauto host run` 单跑）
- **没有云**：所有数据都在本机，不上传任何东西

## 已知限制

- **气球驱动没在真实 VM 上验证过**（开发机是裸机），代码路径和单测都在，但只有你上 VPS 才算真验
- **Windows 跑 Geekbench 要下 ~200 MB 官方包**（走 `cdn.geekbench.com`，暂无国内镜像）
- **Ray tracing / 光追**：这是 Minecraft 服务端工具，与此无关；模拟器那套优化在另一个项目里
- **网页版和原生客户端是两套界面**：功能对齐（安装、启停、玩家、插件、世界、公网、诊断、
  备份、任务、信息都在），但样式各自实现；客户端多一个原生窗口壳，网页版多一层「在浏览器里就能用」
- **`stop()` 的强杀兜底是 90 秒**：超大整合包关服可能超过，超时会强杀（世界已 `save-all`，不会坏档）

## 常见问题

**Q：会不会把我的存档搞坏？**
所有危险动作都走"先备份再动手"：跑分用一次性世界、换数据目录是先复制、卸载默认保留数据、热备是 `save-off` 之后才打包。

**Q：必须联网吗？**
离线包里带了 JDK、jar、Python 轮子、CPython，`Setup-Offline.cmd` 全程 `--no-index`。只有"在线模式"和 Modrinth 搜索需要网。

**Q：端口被占/开两个服？**
每个实例独立端口，向导会从 25565 往上找空位，也会检查 RCON 端口冲突。

**Q：能远程管理吗？**
面板默认只听 `127.0.0.1`。要远程就用 SSH 隧道（`ssh -L 8413:127.0.0.1:8413 user@vps`），别把面板直接开到公网。

## 许可

MIT。第三方组件（Rune、Rust crates、OpenJDK、PaperMC、Modrinth 数据）各自遵守自己的许可，详见包内 `THIRD_PARTY_NOTICES.md`。
