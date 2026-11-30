## v1.15.0 — 面板有了原生窗口，一键开服用 Rune 重画

**界面开始从浏览器搬进原生窗口。**

- **原生客户端 `mcauto-client.exe`**：用 Rune（自带 GPU 渲染器）直接开窗口，走同一套本地 HTTP 接口，
  后端 `web.py` 一行没动。已实现 控制台 / 设置 / 工具 三页，其余七页是占位（一页一页搬）。
- **一键开服窗口重画**：原手写 Win32/GDI 版换成同一个 Rune 工程，八阶段回执、来源卡、渐变进度条行为不变。
- **风格**：右侧刻度栏、苹果 squircle 连续圆角 + 竖向糖衣渐变按键、`backdrop_blur` 镜面玻璃、
  顶部/底部金属渐变、六套配色（镜面·极光·樱雾·森野·琥珀·石墨，`MCAUTO_CLIENT_PALETTE` 切换）。
- **修掉渲染层根因**：Rune 的 `Color` 是线性 sRGB，设计稿的 8 位色值必须过 `srgb_to_linear`
  再塞进去，否则整幅画面会被抬亮一档（这也是之前"暗色不暗、玻璃像塑料"的原因）。
- **客户端源码进仓库**：`client/`（`src/main.rs`、`Cargo.toml`、`README.md`、`fetch_rune.py`、
  `shim/stacker/`）。Rune 本体是 56 MB 源码树，不塞仓库，用 `fetch_rune.py` 按钉死的 rev 抓取，
  逐文件用 git blob sha1 校验（GitHub 的 tar/zip 端点在部分网络下会 `IncompleteRead`）。
- **`shim/stacker`**：`rune-taffy` 依赖 `stacker::maybe_grow`，而它的 build.rs 要 MSVC `cl.exe`；
  没有 MSVC 工具链的机器（xwin + lld-link 那套）会编译失败，换成本地 no-op 实现。
- 修 `upload.py` 两个 bug：Release 标题写死成 1.13 的名字（改成取版本说明第一行）；
  重复上传同名附件必然 422 `already_exists`（改成先比对字节数，相同跳过、不同删了重传）。

# 更新日志

按「你能感觉到什么」写，不是按 commit 写。

## v1.14.0 — 自己会查验新版本，界面开始换成 Rune

### 自动更新（`mcauto upgrade`）

- 数据源就是本仓库的 GitHub Releases：`GET /api/update` 读缓存、`POST /api/update/check`
  强制重查、`POST /api/update/apply` 下载解包并生成替换脚本。命令行是
  `mcauto upgrade --check / --force / --yes`。
- **默认只看不装**。服务器管理工具半夜把自己换了，是最难排查的一类事故，所以
  `check()` 只读、只写一个 6 小时的缓存；真正下载要人点。
- 缓存 6 小时是有原因的：GitHub 未认证请求每小时只有 60 次。
- 替换动作交给生成出来的 `apply-update.cmd` / `apply-update.sh`：它先等旧进程退出再换。
  Windows 上正在被占用的 exe 换不掉，硬换只会把一个好好的安装搞成两半；旧文件会留成
  `mcauto.exe.bak`。
- 解包用 `tarfile.extractall(filter="data")`——升级包是从网上下的，这一层不能关。
- 仓库里还没发布过比当前版本号更新的 Release 时，它会老实说「已经是最新」或
  「仓库里还没有发布过版本」，而不是编一个。

### 界面：用 Rune 重写（进行中）

- 启动器与面板客户端改用 [Rune](https://github.com/anomalyco/rune) 原生 GPU 渲染重写。
  第一屏已完成：侧栏服务器列表、顶栏、10 个页签、控制台日志（按级别着色）、底部状态栏，
  数据来自本地面板的 HTTP 接口（2 秒轮询，实测三台服务器 / 347 行日志）。
- 其余 9 个页签还在搬。

## v1.13.0 — 开服流程有人教，起不来有人查

这一版把"填错了怎么办"和"起不来为什么"两件事补上了。两件事以前都需要你去
论坛翻帖子，现在面板自己会说话。

### 新建服务器：先问你想怎么建，再一格一格教

点「新建服务器」不再直接扔一张表单，而是三步：

1. **你要怎么建**——装整合包（推荐）/ 纯净服务端（Paper·Purpur·原版）/ 先看看有什么包。
2. **填参数**——每个输入框都标了单位，配一句人话解释，还有常用值一点就填：
   - 堆内存：`2G` `4G` `6G` `8G` 一键填；写 `5120` 会被按 MB 理解并存成 `5120M`，
     输入框会跟着变、下面还会说一句"按 MB 理解"，不会静悄悄改掉；
   - 端口：默认挑一个没被占的，提示"同一台机器两个服不能共用"；
   - 名字：只允许字母数字和 `._-`，跟已有的重名会红；
   - MC 版本：写 `1.21.1` 还是 `1.21.11` 是两个东西，格式不对直接拦住。
3. **确认**——六行摘要给你最后看一眼，确认了才真去下载。

而且每一格都是**边填边校验**：不合格的原因直接写在输入框下面，下一步按钮是灰的。
"填错单位"这件事从"开服失败再看日志"变成了"填的时候就知道"。

### 发现：按类型推荐，不再是"自己搜去"

发现页多了五行横向卡片——优化向 / 冒险 RPG / 生物宝可梦 / 科技自动化 / 空岛生存，
每行按下载量排十个，只列标了"服务端能装"的整合包。想搜还是能搜。

### 起不来的时候，它会告诉你为什么

点启动之后如果 Java 进程退了，面板会自动读这次的日志、认出原因、给你一份
"为什么 + 怎么办"，并且存进实例配置里（`last_crash`）——你不用守着屏幕，
过几个小时回来打开控制台，那张红卡片还在。

认得出的原因（都有对应的处理办法，能自动修的还给一个「一键修」按钮）：
堆内存写小了、`-Xms` 和 `-Xmx` 打架、JVM 参数写错、EULA 没同意、端口被占、
Java 版本不对、内存不足、模组不兼容、jar 名字不对、存档损坏、磁盘满、
被系统 OOM killer 杀掉。

守护进程拉起失败时也会记录同样的诊断，并且**守住"一小时最多重启 N 次"**。

### 顺手修的三个真 bug

- **`-Xms` 打架**：切过弹性堆之后 `jvm_flags` 里会带一条 `-Xms`，而面板又会拼
  一条，堆内存一调小就变成"初始堆比最大堆还大"，报错完全看不出是配置问题。
  现在堆内存只由「设置 → 堆内存」决定，其它地方写的 `-Xms/-Xmx` 一律剥掉。
- **重启风暴**：崩溃重启从来不计数，"1 小时最多 3 次"这条限制形同不存在——
  一个坏掉的服会被无限拉起（实测 2 分钟拉起 9 次）。现在计数、到上限就停，
  并且把原因记下来。
- **快速崩溃看不见**：进程比一次巡检（3 秒）还短命时，守护进程根本没看到它
  "活过"，于是既不记日志也不重启。现在用残留的 `mcauto.pid` 兜住这种情况。

- **临时目录改到包内** `.mc-tmp`：VPS 的 `/tmp` 常常很小（有的挂成 tmpfs 一半内存），
  Windows 上 `%TEMP%` 也可能不可写 —— 那种情况下 pip 只会报
  `No usable temporary directory found`，跟真正原因差得很远。启动器现在给子进程
  指定包内临时目录，装依赖不再看系统临时目录的脸色。

## v1.12.0 — 一键开服：双击一个 exe，八个阶段都有回执

以前开服要开命令行、记两条命令、盯着一屏 pip 输出。现在：

- **Windows**：离线包里多了一个 `mcauto.exe`（约 230 KB，Rust + Win32 自绘界面，零运行时依赖）。
  双击它 → 选「离线（用包里的东西）」或「在线（走镜像下最新）」→ 八行阶段条逐条点亮 →
  面板起好后自动开浏览器。
- **Linux**：同一套启动逻辑做成终端界面 `sh mcauto-launch.sh`。VPS 上没有桌面，
  硬塞 GTK/Qt 不现实，所以用上下键选来源、回车开跑，进度就地刷新。
- **八个阶段**：检查离线包 → 准备 Python → 安装依赖 → 安装 mcauto → 准备 Java →
  启动面板 → 打开面板 → 释放内存。每行右侧写具体回执（`jar 3 · 轮子 28 · JDK 1`、
  `3.12.10（包内自带）`、`http://127.0.0.1:8413/ 已就绪`），失败时写原因并把错误码翻成人话。
- **释放内存**：跑完把启动器自己的工作集还给系统（Windows `EmptyWorkingSet`，
  Linux `malloc_trim`），不占着不放。
- **可无人值守**：`MCAUTO_LAUNCH_MODE=offline|online`、`MCAUTO_LAUNCH_PORT`、
  `MCAUTO_LAUNCH_EXIT_AFTER=1`、`MCAUTO_LAUNCH_NOBROWSER=1`。

踩到的三个坑（都写进代码注释了）：`GRADIENT_RECT` 其实是两个 `USHORT`；
`GetStockObject(6)` 是 `WHITE_PEN` 而不是空画笔（结果是每张卡片都被套一圈白边）；
`Rectangle()` 会排除右、下边界，1px 宽的竖条填充为 0，画渐变得用 `FillRect`。

打包前测出来的两个真问题（都是"第一次见"才会暴露的那种）：

- **`core` 步装错目录**：`preflight` 返回的是 `vendor/`，但 `pip install <路径>`
  要的是带 `pyproject.toml` 的包根。Windows 上一直没暴露，因为 `Setup-Offline.cmd`
  早就把 mcauto 装好了、这一步走的是"已经是 1.12.0，跳过"；Linux 或没预装的机器上
  会直接报 `Directory '.../vendor' is not installable`。现在统一用 `_pack_root()` 定位包根。
- **没有 setuptools 的发行版装不上**：`--no-build-isolation` 在某些最小化
  `python3` 上会报 `Cannot import 'setuptools.build_meta'`。兜底那一档改成
  **隔离构建 + `--find-links vendor/wheels`**，用包里那个 setuptools 轮子，仍然不联网。
- 顺带：`_build_offline_pack.py` 之前只加了 `LAUNCH_SH` 常量和文案、忘了真正写文件，
  结果包里没有 `mcauto.exe` 也没有 `mcauto-launch.sh`——现在两者都随包发出，并有断言盯着。

## v1.11.0 — 离线包 + 气球驱动：VPS 上这两件事都得有

### 下载：慢在源上，不是在服务器上

同一份 190 MB 的 Temurin JDK，实测：

| 源 | 速度 |
|---|---|
| `api.adoptium.net`（官方，302 到 GitHub） | **0.07 MB/s** → 四十多分钟 |
| `mirrors.tuna.tsinghua.edu.cn` | **33 MB/s** → 6 秒 |
| `mirrors.nju.edu.cn` | 同量级 |

所以 JDK 的下载路径改成**镜像优先、官方兜底**：先试 CERNET 联合镜像站
（`mirrors.cernet.edu.cn`，教育网会自动挑最近的成员站；Adoptium 目前还没进联邦，
放最前面是为了它进了就自动生效），再试清华、南大、华为，最后才回官方 API。
也可以自己指定：`MCAUTO_JDK_MIRROR='https://.../{major}/jdk/{arch}/{os}/'`。

面板依赖同样不再挤 PyPI：`pip` 走 CERNET 的 PyPI 镜像（实测一次拉齐 14 个轮子 12 秒）。

### 离线包：能带的东西全带上

`_build_offline_pack.py` 打一个包，里面是**已经解压好的 JDK + 服务端 jar + Python 轮子**：

```bash
python _build_offline_pack.py --platform linux-x64 --java 21 --mc 1.21.1
# dist/mcauto-offline-1.11.0-linux-x64.tar.gz    ·  306.6 MB
python _build_offline_pack.py --platform windows-x64 --java 21 --mc 1.21.1
# dist/mcauto-offline-1.11.0-windows-x64.zip     ·  316.7 MB（含包内 CPython）
```

VPS 上只要两条命令，安装过程**一个字节都不下**：

```bash
tar xf mcauto-offline-1.11.0-linux-x64.tar.gz
cd mcauto-offline-1.11.0-linux-x64 && sh install-offline.sh
```

- **Windows 包自带解释器**：`vendor/py/` 里是 CPython 3.12.10 embeddable（31 MB），
  `. _pth` 里手动打开了 `import site`、补了 `Lib/site-packages`，再用包里那堆轮子把
  `pip`/`setuptools`/`wheel` 解进去——所以干净的 Windows Server 上**不用先装 Python**，
  装完还会生成一个 `mcauto.cmd`，固定调用包内那个解释器；
- 轮子覆盖 cp3.10–3.13（linux x86_64 / win amd64 各一套，共 28 个，含 pip+setuptools+wheel），`pip install --no-index --find-links vendor/wheels` 一个包都不联网就装完；
  本机 Python 版本对不上时才退到 CERNET 镜像。
- 服务端 jar 按 **URL 的 sha1** 命名（落地文件名固定是 `paper.jar`/`server.jar`，
  不同 MC 版本必然撞名），`vendor/MANIFEST.json` 把 URL 映射回去。
- meta 缓存让"离线状态下解析版本"也能走通（`http.get_json` 失败时用缓存并提示）。

### 顺手修的两个"一直错的"

- **`pip install .` 装出来叫 `mcauto-1.8.0`**：`pyproject.toml` 里的 `version` 从 1.8.0 起就没再动过，
  只有 `mcauto/__init__.py` 在跟着发版涨。改成 `dynamic = ["version"]` +
  `[tool.setuptools.dynamic] version = { attr = "mcauto.__version__" }`，版本号回到一处真相；
  顺带把 `Homepage` 里没替换掉的 `woduofen-cloud/mcauto` 占位符换成真仓库地址。
- **Windows 的 `install-offline.ps1` 根本跑不起来**：文件是 UTF-8 **无 BOM**、LF 换行，
  Windows PowerShell 5.1 会按 ANSI(936) 读它 → 中文碎成乱码、把引号吃掉，报的却是
  `Unexpected token '}'`（和真实原因完全不相干的错误）。现在 `.ps1` 一律
  UTF-8 **with BOM + CRLF**，并在临时目录里真跑了一遍：`exit 0`、`Successfully installed mcauto-1.11.0`。
- **双击 `mcauto.cmd` 没反应**：包里那个入口只有四行，不带参数时 `python -m mcauto.cli`
  会以退出码 2 结束，窗口瞬间关掉 —— 用户看到的就是"点了没反应"，而这其实是**正常工作**
  （没有子命令当然没法执行）。现在 Windows 包给三个入口，全部带 `pause`、不会闪退：

  | 文件 | 行为 |
  |---|---|
  | `Setup-Offline.cmd` | 调 `install-offline.ps1` 装一遍（带 `-ExecutionPolicy Bypass`），结束停在退出码上 |
  | `start-panel.cmd` | 起面板并两秒后自动开浏览器；关窗即停 |
  | `mcauto.cmd` | 不带参数 = `--version` + 完整帮助 + 常用示例 + `pause`；带参数 = 当 CLI；非 0 退出码会显示并把「No module named」这类安装问题翻译成人话 |

  三个文件都由打包脚本直接写进包（不靠 ps1 生成），所以即使安装那步失败，用户点开也能看到原因。

### 先认错

v1.9.0 里我把气球驱动写成了一句说明——"自家电脑开服用不上"。**这个立场是错的**：
mcauto 是给 VPS 用的，而 KVM/Proxmox 上气球就是「这台 VM 此刻该占多少内存」的旋钮。
把它当注释打发掉，等于漏掉了 VPS 上最省内存的那一环。

### 现在它做什么

- **判定这台是什么，并说明宿主侧要配合什么**：KVM 别关 Ballooning（用 `virsh dommemstat`
  的 `actual` 验证）、Hyper-V 开 `-DynamicMemoryEnabled`、VMware 的内存预留不能设 100%
  （否则气球被锁死）。每家都给到具体命令/开关，不是"装个驱动就行"。
- **读 sysfs 里真能读到的东西**：`deflate_on_oom`、`reporting`、`stable_pages_required`、
  `free_page_reporting`，以及 virtio 设备的 `inflate`/`deflate` 计数。读不到就说读不到。
- **把因果链放进体检**：宿主只收**客户机上空闲的页**，`-Xms == -Xmx` 时 JVM 攥着整份堆，
  气球没东西可收（`actual` 顶在上限）。所以新增一条告警
  `memory_balloon_pinned`（虚拟机 + 有气球 + 钉死堆），带一键「切成弹性堆」；
  切过之后变成 `memory_balloon` 的 ok 条目。
- **面板内存卡多一行**：驱动名 + 宿主侧配合说明 + sysfs 参数。这是机器级信息，
  服务器没在跑的时候也显示。
- **Linux 探测扩了一圈**：`virtio_balloon` / `hv_balloon` / `vmw_balloon` / `vboxguest`，
  外加 `/proc/meminfo` 里的 Balloon 项兜底（有些平台驱动只在这里露头）。

### 兼容

`/api/instances/{name}/memory` 多返回一个 `balloon` 字段，老前端忽略即可；
`memory.virt_info()` 的标题文案变了（现在带驱动名），有按文案做匹配的外部脚本要留意。

## v1.10.0 — 跑分：在一个一次性世界里量

**新增「跑分」卡片**（工具页内存卡下面；命令行为 `mcauto bench`）。点一下，它会停服 →
备份 `server.properties` → 指向一个新建的 `mcauto-bench-*` 世界 → 冷启动 → 空载采样 →
刷 2400 只僵尸再采样 → 强制存盘 → 删掉那个世界 → 属性表放回原样 → 需要的再把服务器开起来。
**你的存档一个字节都不动**。

四个阶段，每个都对应一件真会拖慢服务器的事：

| 阶段 | 量什么 | 为什么它有意义 |
|---|---|---|
| 启动 | 冷启动到 `Done` 的秒数 | 世界生成 + 加载器 + mod 初始化 |
| 空载 | 空载 MSPT 均值 | 有没有东西在偷跑：后台任务、GC 抖动、tick 钩子 |
| 负载 | 2400 只僵尸后的 MSPT 均值 | 实体 tick 是 MC 最重的 CPU 负载 |
| 存盘 | `save-all flush` 往返毫秒 | 写盘能力（磁盘 + 单线程压缩），备份/关服慢就是它 |

分数 = `100 × 参考值 ÷ 实测值`，加权 25/25/35/15。参考值是"8 核 16 线程 + SATA SSD 跑
Paper 1.21 的优秀水平"，所以 **86 分是 A、不是 S**（S 要 90+）。实测本机：启动 7.5s、
空载 1.14 mspt、负载 19.0 mspt（2400 只实体，TPS 19.4）、存盘 112ms → **87 分 A 级**。

**跑分参数是写死的**：视距 10、模拟距离 10、种子 `mcauto-bench`。跨机器对比的前提是被测负载
一样，不统一就没法比；跑完还回你自己的设置。

**拿不到的数不编**：没有 `/mspt`（原版、没装 spark 的 Fabric）时空载/负载标"测不了"，
总分只用剩下两项重新归一，并说明缺了什么。历史存 `<实例>/bench.json`（最近 20 次），
卡片直接显示「vs 上次」的涨跌。

### 修掉

**RCON 每条命令慢 10 秒**（`rcon.py`）。登录后客户端会等一个可选的"探测包"，原版/Paper
根本不发，于是每条命令都白等到 10 秒超时才继续。症状是跑分刷 200 只实体要 33 分钟，
控制台日志里每次 `summon` 间隔正好 10 秒。现在探测只等 50ms，2400 只实体两三秒就刷完。
顺手让跑分复用一条长连接，不把 TCP 握手混进被测数据里。

**跑分把启动时间量成 0.0 秒**。`wait_ready()` 默认从日志开头扫，立刻命中了上一次启动留下的
`Done ( … )`。改用 `start(wait_ready=True)`，它会记住本次启动分隔行的字节偏移。

## v1.9.0 — 内存账本与"把内存还回去"

**新增「内存」卡片**（工具页底部，`mcauto memory` 也能看）。原来只有"进程内存"一个数字，
它会骗人：堆是按 `-Xms` 一次性提交的，"进程 5 GB"可能只用了 500 MB。现在读的是 JVM 自己的
账本（`jcmd GC.heap_info`）：三段条 **已用 / 已提交未用 / 未提交**，外加元空间、**离堆**
（RSS 减去堆和元空间，就是线程栈/直接缓冲/本地库那些）、进程 RSS、`-Xms`。

**新增两种堆模式**，一键切换：

- `pinned`（默认）：`-Xms == -Xmx`，GC 不用扩堆、TPS 最稳，但**内存一直被占着**；
- `elastic`：`-Xms` 只给 25%，加 `SoftMaxHeapSize=80%` / `MaxHeapFreeRatio=25` /
  `ShrinkHeapInSteps`，闲置时 G1 会把整块 region 还给系统。

同一台 Cobblemon 服务端（5 GB 堆）实测：`pinned` 提交 5120 MB / RSS **5693 MB**；
`elastic` 提交 1280 MB / RSS **1609 MB**。代价写清楚了：负载上来要先扩堆，偶尔多几十毫秒停顿。

**气球驱动：先判断，再说话**。`virtio-balloon` / `vmmemctl` / `hv_balloon` 是虚拟机向
hypervisor 还内存的机制，裸机上没有意义。mcauto 会先判断这台是什么机器——在虚拟机里就告诉你
装哪个驱动、怎么开；是裸机就直说"这个方向别看"，然后把真正有效的 `elastic` 摆出来。
这个判断也进了体检。

**新增「立即回收一次」**（`jcmd GC.run`）：会让服务端暂停一小会儿，明确标注只适合体检时用，
不当作日常保养，也不会假装能修内存泄漏。

## v1.8.1 — 截图脱敏 + 两个"手感和它作对"的修复

**修掉「点停止，它又自己起来了」**。原来手动停止是"等进程真正死掉"之后才落标记，而优雅关服要
十几秒到一分多钟；这期间托管守护进程每 3 秒看一次，只会看到"没在跑、也没标记"，于是判定成崩溃
并排队重启——你按停止，它按启动，两边打架。现在停止**一开始就落下 `mcauto.stopped` 标记**，
并且守护进程在"停完 → 启动"的那 1.5 秒窗口里会再查一次标记，查到就取消这次重启并写明原因。

顺带修掉另一个方向的错：守护进程**自己发起的**停止不再留标记（`stop(mark=False)`），
否则它自己写的标记会把它自己后面"要不要重启"的判断搞乱。

**修掉「点一下页面又闪回上一页」**。页签内容由异步请求填充，慢响应回来时你可能已经切走了，它照样
往主区域写自己那一页。现在每个页面在渲染前先确认"我还在当前页签上"，不在就丢弃这次结果；
点当前页签本身只回到顶部，不重绘。

**截图脱敏**：文档模式下「公网」页仍然显示真实主机名（`api_system` 换了，但 `tunnel.detect()`
返回的 `hostname` 没换，而公网页读的是后者）。"主机名 + 主板型号"凑起来足够定位到一台具体机器。

顺带把两处"看着像真的"占位值换成标注保留段：
- 内网地址 `192.168.1.10` → **`192.0.2.10`**（RFC 5737 TEST-NET-1，一看就知道是文档示例，
  不会再被误认为是作者家里的网段）
- 主板型号 → `台式机主板（文档模式已隐去型号）`

对外暴露的占位符只剩两个，都在文档段里：`192.0.2.10`、`203.0.113.7`。

## v1.8.0 — 开服体检

**新增「体检」**：启动 / 连通 / 性能 / 内容四组检查，每条都写清为什么、怎么改，能自动修的
直接给按钮（同意 EULA、换 Java、`server-ip` 改 `0.0.0.0`、端口对齐、开 RCON、改堆、换 G1+Aikar、
调视距、关正版验证、开看门狗、启动穿透、立刻备份、把纯客户端 mod 改名、换成空闲端口）。
评分 `100 - 错误×25 - 警告×7`。

修掉三个误报：加载器那句 `you can ignore this message` 的 `ClassNotFoundException` 不算故障；
崩溃关键词只在 `crash-reports/` 里扫；日志只从最后一次启动看起（否则会把上周的故障当现在的病）。

修掉一个真 bug：实例启动参数为空时 `GET /api/instances/{name}` 直接 500，导致**点不进那台
服务器**——恰恰是最需要体检的时候。

新增 `mcauto doctor [名字] [--fix] [--json]`。

## v1.7.0 — 公网与配色

**新增「公网」**：先判断你是云服务器还是自己电脑（判断依据摊开给你看），再给 7 个穿透方案
（直接公网 / playit.gg / frp / ngrok / Cloudflare Tunnel / Tailscale / 只开内网），每个都写明
免费额度、延迟、玩家端要不要装东西。选中就自动下客户端、生成配置、拉起进程、从日志抓地址；
token 只进 `tunnel.json` 且日志打码；frp 还能一键生成给中转机用的 `frps.toml`。

**六套总体配色**（极光 / 深海 / 樱雾 / 森野 / 琥珀 / 石墨）：换的是背景、面板、边框、强调色、
极光色块、按钮与标题渐变一整套，不是只改一个按钮。

导航栏加长并可滚动，不再硬塞。

## v1.6.0 — 刀剑神域式右侧刻度栏

页签从顶栏搬到右侧悬浮一列：选中项放大 + 该页签自己的色调、左边一条带滑块的刻度条、
分隔线 + 全局「配色」按钮。左侧服务器列表可收起成 76px 竖条（只剩首字母色块），状态记在
`localStorage`。

## v1.5.0 — 落地页

首页改成四屏落地页：视差极光首屏（滚动时三团色块以不同速度平移）→ 这台机器现在（CPU/内存/磁盘
各带读条）→ 我的服务器（每台一张卡，点卡片就是钻进它的小 UI）→ 面板能替你干什么（磁贴）。
卡片随滚动缩放 `0.93 ~ 1.05`。首次打开有游戏式读条，四段真实进度。

## v1.4.0 — 地图互转、插件商城、版本切换

- **地图**：服务端世界 ⇄ 客户端存档一键互转。整目录复制、校验 `level.dat` 是能读出 `DataVersion`
  的 gzip NBT、删掉 `session.lock`；导出包内部多包一层存档次名，zip 直接丢进
  `.minecraft/saves/` 就能玩；导入同名世界自动改名备份。
- **插件商城**：按你的服务端版本过滤，已装的读 `plugin.yml` 显示名字版本，可卸。
- **版本切换**：Paper/Purpur/原版版本自助选，换版本时旧 jar 进 `backups/`，`mods/`、世界不动。
- 开纯净端时自动推荐一套基础插件/优化 mod（`recommend_data.py`，每条都在 Modrinth 校验过）。

## v1.3.0 — 整合包页与图形化性能

整合包页：当前 mod 清单，每个都有 Modrinth 主页链接和简介、可单独停用，SHA-1 反查（缓存键是
「文件名+大小」，180 MB 的包第二次打开 0.1 秒）。工具页加实时负载双轴大图、详细/简略开关。

## v1.2.0 — 托管

守护进程：崩溃自动拉起、定时重启（分档公告）、自动备份（热备 + 原子写 + 轮转）、内存看门狗、
定时命令。策略面板 + `policy` / `backup` / `host` 命令。开机自启只建一个计划任务（两个会抢同一个
世界目录，直接坏档）。

## v1.1.0 — Windows Server 一键包

`Setup-Mcauto.cmd` 九步部署：环境检测、Python、目录与 venv、Java、按硬件调参、托管策略、
防火墙、开机自启。`tune` 按物理内存和核数现算堆和 GC 线程数。

## v1.0.0 — 第一版

从 Modrinth 装整合包（按 `env.server` 过滤 mod）、装 Paper/Purpur/原版、启动/停止/日志/RCON、
网页面板（控制台、玩家、设置、信息、发现、任务）。
