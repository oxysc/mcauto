# mcauto

**一条命令，把 Minecraft 整合包 / 服务端装到 VPS 或 Windows Server 上，然后帮你看住它。**

从 Modrinth 拉整合包、备好对应版本的 Java、铺好 mod、生成启动参数、给个网页面板，
再加上自动重启、定时备份、开服体检、内网穿透——这些原本要翻半小时教程的事，现在是
`mcauto install <整合包>` 加一个「启动」。

<p align="center">
  <img src="docs/images/home.png" alt="mcauto 首页" width="100%">
</p>

```
支持：Fabric · NeoForge · Forge · Quilt · Paper · Purpur · 原版
平台：Windows（含 Windows Server）· Linux（Debian/Ubuntu 系）
```

---

## 目录

- [它能替你干什么](#它能替你干什么)
- [30 秒上手](#30-秒上手)
- [界面](#界面)
- [命令一览](#命令一览)
- [托管：崩了自己起、到点自己备份](#托管崩了自己起到点自己备份)
- [开服体检：先说清楚为什么开不起来](#开服体检先说清楚为什么开不起来)
- [起不来的时候，它会告诉你怎么回事](#起不来的时候它会告诉你怎么回事)
- [跑分：在一个一次性世界里量，不碰你的存档](#跑分在一个一次性世界里量不碰你的存档)
- [公网：云服务器 / 自己电脑，一键穿透](#公网云服务器--自己电脑一键穿透)
- [内存：到底谁在占，能不能还回去](#内存到底谁在占能不能还回去)
- [Windows Server 一键部署](#windows-server-一键部署)
- [它是怎么工作的](#它是怎么工作的)
- [性能占用](#性能占用)
- [已知限制](#已知限制)
- [常见问题](#常见问题)
- [许可](#许可)

---

## 它能替你干什么

| 你原本要做的 | mcauto 的做法 |
|---|---|
| 在 Modrinth 里翻半天，确认「这个包服务端能不能开」 | `search --server-only` / 面板里只看**服务端能装**的包 |
| 手动下 mrpack、解压、挑出 `mods/` 里服务端需要的那一半 | 读 `modrinth.index.json`，按 `env.server` 过滤，客户端专用的自动跳过 |
| 找 Java 21、配 `JAVA_HOME`、发现 mod 硬依赖「必须 21」而本机是 27 | 自己下 Temurin，**精确匹配主版本**，装错了下次启动自动换回来 |
| 抄一套 JVM 参数，但不知道 4 核和 16 核该抄哪套 | 按物理核数/内存现算 G1 + Aikar 参数，`tune` 一条命令写进实例 |
| 开服后崩了没人管，第二天发现停了 8 小时 | 守护进程盯着，非正常退出按策略拉起；手动停的不会被误拉起 |
| 备份靠手动，热备还可能压到半截区块 | `save-off` → `save-all flush` → 打包 → `save-on`，原子写入，轮转保留 |
| 连不上不知道是端口、防火墙、还是根本没有公网 IP | 「体检」四组检查，每条写清原因和改法，能自动修的带按钮 |
| 家里电脑开服，朋友连不进来 | 判断你是云还是家用机，给 7 个穿透方案并帮你装好客户端 |

## 30 秒上手

```bash
pip install mcauto            # 或 pip install "mcauto[web]" 连面板一起装
mcauto search --server-only   # 看看哪些包服务端能开
mcauto install cobblemon-fabric --accept-eula --start
```

网页面板（服务器跑着的时候看日志/指标最方便）：

```bash
mcauto web --port 8412
# 浏览器打开 http://127.0.0.1:8412
```

Windows 上不想敲命令，直接运行一键包里的 `Setup-Mcauto.cmd`（自动检测环境、下 Python 和
Java、建目录、按硬件调参、装计划任务）。

## 界面

面板有 14 个页签，右侧是一条可收起的悬浮导航（选中项会放大，带刻度条）：

<p align="center">
  <img src="docs/images/console.png" alt="控制台：环形指标 + 实时日志 + 命令" width="100%">
  <br><sub>控制台：环形指标（CPU / 内存 / 线程 / 运行时长 / TPS / 在线）、按级别着色的日志、直接发命令</sub>
</p>

<p align="center">
  <img src="docs/images/tools.png" alt="诊断工具" width="100%">
  <br><sub>诊断工具：磁盘被谁吃了、端口占用、日志体积、崩溃报告、玩家时长、日志搜索、实时负载大图</sub>
</p>

<p align="center">
  <img src="docs/images/pack.png" alt="整合包：mod 清单 + 主页链接" width="100%">
  <br><sub>整合包：当前 mod 清单，每个都有 Modrinth 主页链接和简介，可单独停用；一眼看出哪些有新版</sub>
</p>

<p align="center">
  <img src="docs/images/plugins.png" alt="插件商城" width="100%">
  <br><sub>插件商城：按你的服务端版本过滤，开纯净端时还会推荐一套基础插件（LuckPerms / CoreProtect / Chunky …）</sub>
</p>

主题可整体切换，换的是背景、面板、边框、强调色、极光色块一整套，不是只改一个按钮：

<p align="center">
  <img src="docs/images/themes.png" alt="六套配色" width="60%">
  <br><sub>极光 / 深海 / 樱雾 / 森野 / 琥珀 / 石墨</sub>
</p>

<p align="center">
  <img src="docs/images/theme-forest.png" alt="森野主题" width="100%">
</p>

侧栏可以收成一条竖条，把屏幕让给服务器：

<p align="center">
  <img src="docs/images/slim.png" alt="侧栏收起" width="100%">
</p>

## 一键开服：双击一个 exe 就开起来

不想碰命令行的人用这个。离线包里带了启动器：

| 平台 | 入口 | 形态 |
|---|---|---|
| Windows | `mcauto.exe` | 深色图形窗口，和面板同一套配色 |
| Linux / VPS | `sh mcauto-launch.sh` | 终端界面（服务器没桌面） |

![一键开服启动器](docs/images/launcher.png)

**Windows 三步**：

```
解压 mcauto-offline-<版本>-windows-x64.zip
双击 Setup-Offline.cmd     # 装依赖，全程离线
双击 mcauto.exe            # 选来源 → 看阶段 → 面板自己打开
```

**Linux 两步**：

```
tar xf mcauto-offline-<版本>-linux-x64.tar.gz && cd mcauto-offline-*
sh install-offline.sh && sh mcauto-launch.sh
```

窗口里有两张卡片，点一张就开始：

- **离线（用包里的东西）**：完全不联网。JDK、服务端 jar、Python 轮子、Python 解释器都在
  `vendor/` 里，装的就是包里的版本。
- **在线（走镜像下最新）**：第一次要联网，JDK 走清华/南大/华为镜像，jar 走官方，
  轮子走 CERNET 镜像；镜像全不通才回落到官方源。

跑起来以后是八行阶段，每行右边写具体回执，不是转圈：

```
✓ 检查离线包    vendor · jar 3 · 轮子 28 · JDK 1
✓ 准备 Python   3.12.10（包内自带）python.exe
✓ 安装面板依赖  用包里的轮子装好了，全程没联网
· 安装 mcauto   已经是 1.12.0，跳过
✓ 准备 Java     Java 21 · jdk-21.0.13.1+2
✓ 启动面板      http://127.0.0.1:8413/ 已就绪
✓ 打开面板      浏览器已打开
✓ 释放内存      启动器本身只占 N MB，工作集已还给系统
```

失败时那一行写清楚原因（比如「没找到 python3」「端口被占用」「Java 21 装不上」），
并把退出码翻成人话，不会只闪一下就没了。

想交给脚本跑（无人值守 / CI）用环境变量：

| 变量 | 作用 |
|---|---|
| `MCAUTO_LAUNCH_MODE=offline\|online` | 跳过选卡片，直接开跑 |
| `MCAUTO_LAUNCH_PORT=8413` | 面板端口 |
| `MCAUTO_LAUNCH_NOBROWSER=1` | 不自动开浏览器 |
| `MCAUTO_LAUNCH_EXIT_AFTER=1` | 跑完自动关窗（失败等 2.5 秒，成功 1.2 秒） |
| `MCAUTO_LAUNCH_PY=<路径>` | 指定解释器（默认用包里的） |

## 起不来的时候，它会告诉你怎么回事

点启动之后如果 Java 进程退了，控制台顶部会自动出现一张红卡片：

```
上次启动失败：找不到启动用的 jar
  实例目录里的服务端 jar 被删了或还没装完（安装中断、手动拖过目录）…
  1. 面板：整合包 → 一键更新（会重新校验并补齐 jar）
  2. 或重新装一遍这个服务器
  3. 别手动重命名服务端 jar：mcauto 记的是安装时那个名字
  [重新检测] [先不管]    看日志末尾（判断依据）
```

- 能认出：堆内存写小、`-Xms/-Xmx` 打架、JVM 参数写错、EULA 没同意、端口被占、
  Java 版本不对、内存不足、模组不兼容、jar 名字不对、存档损坏、磁盘满、被 OOM。
- 诊断会存进实例配置，**你不用守着屏幕**——过几个小时回来打开控制台，卡片还在。
- 能确定的一步就能修：`[一键修]` 会改配置、换端口、装 Java、恢复默认 JVM 参数。
- 守护进程自动重启失败时也会记录同样的诊断，并且守住"一小时最多重启 N 次"。

新建服务器的向导同样是为了少踩坑：每个输入框都标单位、有一句话解释、
写错了当场红，堆内存写 `5120` 会按 MB 存成 `5120M` 并回填到输入框。

## 自己会查验新版本

面板和客户端都会定期看一眼仓库的 Releases，但**默认只看不装**：

```bash
mcauto upgrade --check      # 只查，输出"有新版本 1.13.0 → 1.14.0（下载 317 MB）"
mcauto upgrade             # 查 + 下载 + 解包 + 生成替换脚本
mcauto upgrade --force     # 忽略 6 小时缓存重查
```

界面上对应三个接口：`GET /api/update`（读缓存）、`POST /api/update/check`（强制重查）、
`POST /api/update/apply`（下载并准备替换）。为什么要"准备"而不是"直接换"：

- Windows 上正在运行的 `mcauto.exe` 和工作目录是换不掉的；
- 它会生成 `apply-update.cmd`，等你关掉 mcauto 之后双击它，脚本先轮询确认进程退出，
  再把旧目录改名成 `.bak`、复制新文件、重新启动。旧版本留在 `mcauto.exe.bak`，出问题能换回来。

下载缓存在 `<包>/.mcauto-update/`，解包用 `filter="data"`（拒绝绝对路径和 `../` 逃逸），
大小对不上会重下——升级包下坏了的后果比"没升级"严重得多。


## 命令一览

| 命令 | 作用 |
|---|---|
| `search` / `crawl` | 搜整合包 / 批量抓清单成 JSON |
| `info` / `inspect` | 包详情 / 检查本地 `.mrpack` |
| `install` | 把整合包装成服务器（`--version --mc --memory --port --dry-run --start`） |
| `server` | 装 Paper / Purpur / 原版（`--kind paper --mc 1.21.11`） |
| `list` / `status` | 所有服务器 / 单个详情 |
| `start` / `stop` / `restart` | 生命周期，`start -f` 前台跑并跟日志 |
| `logs` / `cmd` | 日志（`-f` 跟随）/ 通过 RCON 发命令 |
| `update` / `remove` | 升到新版本并按新清单增删 mod / 删除 |
| `backup` | `list` / `create` / `restore` / `delete` |
| `policy` | 托管策略：`--preset basic\|standard\|aggressive` 或 `--set key=value` |
| `host` | 只跑托管守护进程：`run` / `status` / `backup` |
| `doctor` | 开服体检，`--fix` 一键修 |
| `bench` | 跑分：一次性世界里量启动 / tick / 存盘，给分数和历史对比 |
| `memory` | 内存账本与堆模式：`--gc` / `--mode pinned\|elastic` / `--virt` |
| `tune` | 按硬件现算堆/GC/视距，`--apply` 写进实例 |
| `java` | `list` / `install 21` |
| `config` | `show` / `set` |
| `web` | 启动面板（同时带托管守护进程） |
| `autostart` | Windows 计划任务：`install` / `remove` / `status` |

## 托管：崩了自己起、到点自己备份

<p align="center">
  <img src="docs/images/home-sections.png" alt="总览与服务器卡" width="100%">
</p>

`mcauto host run`（或面板里开着）就有一个守护进程每 3 秒巡检一次：

- **崩溃自动重启**：非正常退出才拉起，等 15 秒、每小时最多 3 次，防「一起来就崩」的循环烧 CPU
- **手动停的不拉起**：`stop` 会留一个 `mcauto.stopped` 标记，守护进程看到就当「人让它停的」
- **定时重启**：支持 `04:00` 这种时间点，重启前按 300/180/120/60/30/15/10/5 秒分档在游戏里公告
- **自动备份**：热备会先 `save-off` → `save-all flush`，打完包再 `save-on`；写 `.zip.part` 再原子替换；
  只备世界和配置，**不备 `mods/`**（一个 183 MB 的 mods 目录每 6 小时备一份，一天就 700 MB）
- **还原也安全**：还原前自动再备一份，同名世界旧档改名 `<名字>.bak-<时间>` 而不是删掉
- **内存看门狗**：进程内存超过阈值就重启（整合包内存泄漏的兜底）
- **定时命令**：`08:30 = say 早上好` 这种

## 开服体检：先说清楚为什么开不起来

<p align="center">
  <img src="docs/images/doctor.png" alt="开服体检" width="100%">
</p>

四组检查，每条都写**为什么**、**怎么改**、**能不能一键改**：

| 组 | 查什么 |
|---|---|
| 启动 | EULA、Java 版本是否精确匹配、端口被占、`server-port` 与实例端口不一致、`server-ip` 绑到不存在的地址、世界目录缺 `level.dat`、磁盘不足、日志致命行、崩溃报告死因 |
| 连通 | 端口 <1024、有无公网 IPv4、穿透没跑/没地址、内网自连、`online-mode=false` |
| 性能 | 堆超物理内存 70%、低于建议值、核数与视距是否相称、单通道内存、JVM 没用 G1+Aikar、大堆没开看门狗 |
| 内容 | `mods/` 里有纯客户端 mod、Paper 的 `mods/` 里塞了插件、备份关着/太久没备 |

评分 `100 - 错误×25 - 警告×7`——一个错误就掉 25 分，因为「开不起来」没有 80 分。

刻意的取舍：**不猜**。拿不到的信息写「查不到」，不用默认值假装检查过；日志只从最后一次
启动看起，不把上周那次故障翻出来当现在的病。

## 跑分：在一个一次性世界里量，不碰你的存档

<p align="center">
  <img src="docs/images/bench.png" alt="跑分" width="100%">
</p>

点「开始跑分」，它会自己走完五步：**停服 → 备份 `server.properties` → 指向一个新建的
`mcauto-bench-*` 世界 → 冷启动 / 空载采样 / 刷 2400 只实体再采样 / 强制存盘 → 删掉那个世界、
把属性表放回原样、需要的再把服务器开起来**。你的存档一个字节都不动。

| 阶段 | 量什么 | 为什么它有意义 |
|---|---|---|
| 启动 | 冷启动到 `Done` 的秒数 | 世界生成 + 加载器 + mod 初始化 |
| 空载 | 空载 MSPT 均值 | 有没有东西在偷跑：后台任务、GC 抖动、tick 钩子 |
| 负载 | 2400 只僵尸后的 MSPT 均值 | 实体 tick 是 MC 最重的 CPU 负载 |
| 存盘 | `save-all flush` 往返毫秒 | 写盘能力（磁盘 + 单线程压缩），备份/关服慢就是它 |

分数 = `100 × 参考值 ÷ 实测值`，加权 25 / 25 / 35 / 15。参考值是"8 核 16 线程 + SATA SSD 跑
Paper 1.21 的优秀水平"，所以 **86 分是 A、不是 S**（S 要 90+）。本机实测：启动 7.5s ·
空载 1.14 mspt · 负载 19.0 mspt（2400 实体，TPS 19.4）· 存盘 112ms → **87 分 A 级**。

几个刻意的决定：

- **参数写死**（视距 10、模拟距离 10、种子 `mcauto-bench`）。跨机器对比的前提是被测负载一样，
  不统一就没法比；跑完还回你自己的设置。
- **看 MSPT 不看 TPS**。MSPT 从 5ms 涨到 15ms 时 TPS 还是 20.0，但玩家已经能感觉到卡。
- **拿不到的数不编**。没有 `/mspt`（原版、没装 spark 的 Fabric）时那两项标"测不了"，
  总分只用剩下两项重新归一，并说明缺了什么。
- **Paper 和整合包的总分不可比**。后者光加载 mod 就要 40 秒，启动分天然低；这个分数适合量
  「同一台机器的前后变化」。历史存 `<实例>/bench.json`（最近 20 次），卡片直接显示「vs 上次」。

## 公网：云服务器 / 自己电脑，一键穿透

<p align="center">
  <img src="docs/images/tunnel.png" alt="公网页" width="100%">
</p>

先判断你这台是什么机器，并把判断依据摊开给你看：

| 判断 | 依据 | 结论 |
|---|---|---|
| 云服务器 | 主板/型号带 `KVM`、`VMware`、`Amazon EC2`、各云厂商字样；开机几十天不关；核数少 | 有公网 IP，**绑 `0.0.0.0` + 安全组放行端口**就够，不需要穿透 |
| 自己电脑 | 真实消费级主板型号、开机不到一天、核数多 | 在 NAT 后面，**默认谁也连不进来**：路由端口映射，或选一个穿透方案 |

七个方案，每个都写明免费额度、延迟、玩家端要不要装东西、你要做什么：直接公网 / **playit.gg**
（家用首选，给固定域名）/ frp（有自己的云服务器）/ ngrok（临时，地址每次变）/ Cloudflare
Tunnel / Tailscale（私有网络）/ 只开内网。

选好就帮你下客户端（官方 release，挑不到资产直接报错而不是瞎猜 URL）、生成配置、脱离进程拉起，
再从日志里抓出对外地址。token / secret key 只写进 `<实例>/tunnel.json`，日志里打码。

## 内存：到底谁在占，能不能还回去

<p align="center">
  <img src="docs/images/memory.png" alt="内存账本（钉死堆）" width="100%">
</p>

面板上那个"进程内存"会骗人。堆是按 `-Xms` **一次性提交**的，所以「进程 5 GB」可能只用了
500 MB；反过来堆到 95% 才是真要 OOM。所以这里读的是 JVM 自己的账本（`jcmd <pid> GC.heap_info`），
三段条分别是 **已用 / 已提交未用 / 未提交**，下面四个数：元空间、**离堆**（RSS 减掉堆和元空间
剩下的线程栈/直接缓冲/本地库）、进程 RSS、`-Xms`。

### 两种堆模式

| 模式 | 参数 | 好处 | 代价 |
|---|---|---|---|
| `pinned`（默认） | `-Xms == -Xmx` | GC 不用扩堆，TPS 最稳（Aikar 的建议） | **内存一直被占着**：G1 无权把空闲 region 还回去 |
| `elastic` | `-Xms` 只给 25%，加 `-XX:SoftMaxHeapSize=80%`、`-XX:MaxHeapFreeRatio=25`、`-XX:+ShrinkHeapInSteps` | 闲置时 JVM 把页还给系统，任务管理器里的数字真的会降 | 负载上来要先扩堆，偶尔多几十毫秒停顿 |

同一台 Cobblemon 服务端（5 GB 堆）实测：

| | 已提交堆 | 进程 RSS |
|---|---|---|
| `pinned` | 5120 MB | **5693 MB** |
| `elastic` | 1280 MB | **1609 MB** |

<p align="center">
  <img src="docs/images/memory-elastic.png" alt="内存账本（弹性堆）" width="100%">
</p>

按钮叫「切回 elastic（省内存）」/「切回 pinned（TPS 更稳）」，改的是启动参数，下次启动生效。
还有一个「立即回收一次」（`jcmd GC.run`）——它会让服务端暂停一小会儿，**只适合体检时用，
不是日常保养**，也救不了内存泄漏。

### 气球驱动：VPS 上是正经功能，不是摆设

> 这段是**改过的立场**。最初我把它当成"自家电脑开服，气球没意义"的一条说明，
> 直到明确这软件是给 VPS 用的——KVM/Proxmox 上气球就是「这台 VM 此刻该占多少内存」
> 的旋钮，`virsh dommemstat` 里那个 `actual` 就是它。

气球驱动（`virtio_balloon` / `hv_balloon` / `vmw_balloon` / `vmmemctl`）是**客户机把闲置
内存交还宿主**的机制。宿主要收回内存时吹大气球，客户机把空闲页交出去，宿主再分给别的租户。

| 平台 | 客户机里要有的东西 | 宿主侧必须配合 | 怎么证明它真在工作 |
|---|---|---|---|
| KVM / Proxmox | `virtio_balloon`（内核自带，`modprobe virtio_balloon`） | 虚拟机设置里别关 Ballooning | `virsh dommemstat <域>` 的 `actual` 会随压力变 |
| Hyper-V | `hv_balloon`（Windows 集成服务 / Linux `hyperv-daemons`） | `Set-VMMemory -DynamicMemoryEnabled $true` | 宿主「动态内存」里看「当前分配」 |
| VMware | `vmw_balloon` / `vmmemctl`（`open-vm-tools`） | 虚拟机的**内存预留别设 100%**，否则气球被锁死 | `esxtop` 里 `MCTL` 列 |
| VirtualBox | 增强功能包 | — | 少见，一般不用管 |

#### 关键因果链（很多人卡在这一步）

宿主只收**客户机上空闲的页**。`-Xms == -Xmx` 时 JVM 把整份堆攥死，客户机没有空闲页可交，
宿主来要内存也只能干看着——`actual` 会一直顶在上限，**气球装了等于没装**。

```
堆切 elastic  →  JVM 把闲置页还给客户机系统  →  气球把这些页还给宿主
   （我们能做的）        （JVM 做的）                （宿主做的）
```

所以正确顺序是：**先看堆模式，再看气球**。面板的内存卡现在直接告诉你三件事：

- 驱动在不在（`virtio_balloon` / `hv_balloon` / …）
- sysfs 里能读到什么（`deflate_on_oom`、`reporting`、`stable_pages_required`、`inflate`/`deflate` 计数）
- 当前是钉死堆还是弹性堆，以及该不该切

体检里也有一条对应的：**虚拟机 + 有气球 + 堆钉死 → 告警，并给一键「切成弹性堆」**。

#### 两句话说清边界

- 气球救的是**宿主的内存账单**（你能在同一台物理机上多开几台），不是这台 VM 的 TPS。
- 气球由宿主驱动，客户机只能"配合"（少占），不能"命令"它吹多大。谁跟你说"装个驱动就能
  立刻把内存降下来"，那是在卖概念。

## Windows Server 一键部署

从 [Releases](../../releases) 下载 `mcauto-win-x.y.z.zip`，解压后右键 `Setup-Mcauto.cmd`
以管理员身份运行，九步全自动：

```
[1] 环境检测    位数 / 核数 / 内存 / 目标盘剩余 / 长路径 / 端口占用
[2] 定位 Python 3.10+（没有就装 3.12，国内自动切镜像）
[3] 建数据目录 + venv + 装依赖
[4] 准备 Java   按需下 Temurin 21/25
[5] 性能调参    按物理内存和核数算堆和 GC 线程数
[6] 托管策略    给每台服务器套「标准」预设
[7] 防火墙      放行面板端口、25565 TCP/UDP、RCON
[8] 开机自启    一个计划任务：登录后拉起面板 + 托管守护进程
```

细节见 [deploy/win/README-WINSERVER.md](deploy/win/README-WINSERVER.md)。
Linux/VPS 见 [deploy/DEPLOY-VPS.md](deploy/DEPLOY-VPS.md)。

## 它是怎么工作的

```
Modrinth API ─► modrinth.py ─► mrpack.py ─────────► mods/（按 env.server 过滤）
                    │
                    ├─► loaders.py ─► Fabric/NeoForge/Forge/Paper/Purpur 安装器
                    └─► java.py    ─► 精确主版本的 Temurin

manager.py（实例 = 一个目录 + mcauto.json）─► JVM 子进程 + RCON
      │
      ├─ policy.py  策略解析（一个地方定义，CLI/面板/守护进程共用）
      ├─ backup.py  热备 / 原子写 / 轮转 / 还原前快照
      ├─ host.py    守护进程（崩溃拉起、定时重启、备份、看门狗）
      ├─ diagnose.py 体检（启动/连通/性能/内容）
      ├─ tunnel.py  公网判断 + 七种穿透
      └─ web.py + webui*.py  面板（FastAPI + 单页前端，零 CDN、零构建）
```

几个实现上的取舍：

- **面板零前端构建**：CSS/JS 全部内联在包里，没有 npm、没有 CDN。可以在完全没有外网的
  内网机器上跑。
- **不依赖 `psutil`**：CPU/内存/线程数直接读 Windows `GetProcessTimes`/`GetProcessMemoryInfo`、
  Linux `/proc`。只为了四个数不值得多一个二进制依赖。
- **RCON 连接复用**：1 秒一次轮询如果每次重连，服务端日志会被 `RCON Client ... started` 刷满
  （实测 60 行里 30 行是这种噪声）。现在一个实例一条长连接，玩家列表再缓存 2 秒。
- **指标后台采样**：`/stats` 从 205 ms 降到 1 ms 的做法是把「现采」改成「后台 2 秒一采 + 缓存」。

## 性能占用

在一台 8 核 16 线程 / 23 GB 内存 / Windows 11 的机器上实测面板本身：

| 指标 | 数值 |
|---|---|
| 内存 | ≈ 58 MB RSS、9 个线程 |
| CPU | 空载 0.00%（单核 0.02%） |
| `/api/system` | 0.9 ms |
| `/api/instances` | 1.3 ms |
| `/api/instances/{n}/logs` | 2.0 ms |
| `/api/instances/{n}/stats` | **1.0 ms** |
| `/api/instances/{n}/mods`（34 个 jar，缓存命中） | 128 ms（冷读 2527 ms） |

## 已知限制

- **不改客户端**：只负责服务端。玩家还是得用官方启动器/整合包客户端连进来。
- **体检做不了外网连通性测试**：那需要另一台机器，它只能告诉你「有没有公网 IP、穿透有没有起、
  内网通不通」。
- **世界只搬运、不降级**：服务端世界和单机存档是同一种格式，所以能互转并删掉 `session.lock`；
  但 `DataVersion` 高的档在低版本里会缺方块，真降级要用 Amulet/MCA Selector。
- **`mods.py` 与 `plugins.py` 分开**：插件和 mod 是两种 `project_type`、装在不同目录、元数据也
  不同，混在一起两边都难读。
- **不代注册账号**：playit / ngrok / Cloudflare 的账号要你自己注册，替用户点「同意服务条款」不合适。
- **只在 Windows 上完整验证过**：Linux 路径（systemd、`/proc`、POSIX 信号）都实现了，但真机
  验证请以你的发行版为准。

## 常见问题

**Q：整合包显示「服务端装不了」？**
纯客户端包（`server_side = unsupported`）——服务端没有客户端渲染那套东西，装了也开不起来，
所以直接拒绝而不是装一半。

**Q：Java 版本高了不行吗？**
不行。很多 mod 把 Java 主版本写成硬依赖（Cobblemon 就明确要求 21），27 会被加载器直接拒绝。
所以 mcauto 是**精确匹配**，不是「大于等于」。

**Q：为什么不备份 `mods/`？**
体积。一个 183 MB 的 mods 目录每 6 小时一份一天就 700 MB，而 mods 是可以重新下载的。
要备就把 glob 加进策略。

**Q：面板能不能放公网？**
可以，但必须设 `MCAUTO_TOKEN` 环境变量，所有请求要带 token。监听 `0.0.0.0` 时面板会主动提醒。

## 许可

[MIT](LICENSE)
