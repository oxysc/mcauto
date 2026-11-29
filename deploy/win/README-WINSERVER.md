# mcauto Windows Server 部署说明

一个包，双击，装完就能用。装的过程中会自动做这些事，每一步都在窗口里打印检测结果：

| 步骤 | 做什么 | 依据 |
|---|---|---|
| 环境检测 | Windows 版本/是否 Server、CPU 物理核与逻辑核、内存、磁盘剩余、长路径开关、端口占用 | 缺长路径会自动 `LongPathsEnabled=1`（整合包解压路径很深，不开会中途失败） |
| Python | 找现成的 3.10+ 64 位；找不到就 winget，再不行下载官方安装包静默装 | 只需装一次，之后都跑在独立的 venv 里 |
| 目录 | 建数据目录 + `.venv`，`pip install mcauto[web]` | 数据目录写进机器级 `MCAUTO_HOME`，计划任务和别的窗口都能找对地方 |
| Java | 用 mcauto 自己从 Adoptium 下 Temurin 21（和 25） | 装服务器时还会按 `server.jar` 的实际要求补/换 |
| **性能检测** | 按物理核/逻辑核/物理内存现算堆、GC 线程、视距、最大玩家数 | 见下节 |
| 防火墙 | 放行面板端口、25565/TCP+UDP、25575/TCP | |
| 开机自启 | 面板一个计划任务，每个服务器各一个 | `-AsSystem` 时用 SYSTEM + 开机触发，重启后无需登录 |

## 用法

```powershell
# 最省事：右键 Setup-Mcauto.cmd → 以管理员身份运行，回车
# 或者直接用参数跑：
.\install.ps1                                   # C:\mcauto，面板 8412
.\install.ps1 -DataDir D:\mcauto               # 换数据目录（推荐放大盘）
.\install.ps1 -AsSystem                        # 开机自启（Server 推荐）
.\install.ps1 -Mirror aliyun                   # pip 走阿里云
.\install.ps1 -PanelPort 9000 -PanelHost 0.0.0.0
.\install.ps1 -SkipJava -NoTasks -NoFirewall   # 只装本体
.\install.ps1 -WhatIf                          # 只体检，不改任何东西
```

全程幂等：重复跑只更新配置和任务，不会动你已有的服务器存档。

## 自动调参是怎么算的（`mcauto tune`）

**为什么需要它**：整合包模板里的 `-Xmx4G` 是"在 4 GB 小机器上也能跑"的下限值。
同一份配置放到 16 核 64 GB 的 Windows Server 上，JVM 会按逻辑核开一堆 GC 线程，
而堆还是 4G——结果是频繁 Full GC + GC 线程和主线程抢核，比小机器还卡。

**怎么算**：

- **堆**：物理内存的 45%，上限 12 GB，永远给系统留 2 GB，对齐 512 MB。
  同机开 N 个实例就 ÷N（`mcauto tune --all` 会自动算这个，避免两个实例一起挤爆内存）。
- **多核优化**（三个参数配合才算"用上多核"）：
  - `-XX:ActiveProcessorCount=<逻辑核>` —— Windows Server 上 JVM 有时只认出物理核，
    显式告诉它，红石/区块生成这类并行任务才会真的铺开；
  - `-XX:ParallelGCThreads=<min(核数,8)>` —— JDK 官方公式在 32 核上会算出 23 条 GC 线程，
    对 MC 这种单线程主导的负载只会互相抢，封顶 8；
  - `-XX:ConcGCThreads=<Parallel/4>`、`-XX:G1HeapRegionSize=<4M/8M/16M 按堆大小>`，
    堆 ≥ 8 GB 且物理核 ≥ 8 时再加 `-XX:G1PeriodicGCInterval=60000`（闲时定期回收）。
- **server.properties**：视距按物理核（≤2→6、≤4→8、其余 10，堆 < 3G 再压到 6）、
  模拟距离 = 视距-4 且不低于 4、最大玩家数按堆、`sync-chunk-writes=false`
  （每次存盘强制刷盘是卡顿大户）、`entity-broadcast-range-percentage`。
- **只补不改**：`apply` 只补缺失的键，你手动改过的一律不动；端口/RCON 由 mcauto 自己管。

命令：

```powershell
mcauto tune                    # 只打印建议，不改文件
mcauto tune --all --apply      # 写进所有已停止的服务器
mcauto tune paper-01 --apply   # 只改一个
mcauto tune --json             # 给脚本吃
```

## 自启任务

```powershell
mcauto autostart install --system   # 面板 + 托管守护进程，开机即启（SYSTEM）
mcauto autostart status
mcauto autostart remove
```

任务都在任务计划程序的 `mcauto\` 文件夹下，删除只删这一组，不碰别的任务。
**只建一个任务**：面板进程里带着托管守护进程。早先"面板 + 每个服务器各一个任务"
的写法会让两套机制抢同一个世界目录，服务器会坏档。

想只要托管、不要面板（最省资源）：

```powershell
mcauto autostart install --system --headless
```

**注意**：默认（不加 `--system`）是"用户登录时"触发，服务器重启后必须有人登录一次。
真正无人值守请用 `--system`。

## 托管：崩了自己起、到点自己备份

部署脚本会给每台服务器套「标准」策略（自启 + 崩溃自动重启 + 每 6 小时备份留 14 份
+ 每天 04:00 定时重启并提前 5 分钟公告）。之后随时可改：

```powershell
mcauto policy show my-server
mcauto policy set my-server --preset basic|standard|aggressive
mcauto policy set my-server --set restart_at=04:00,16:00 --set backup_keep=24
mcauto backup list my-server
mcauto backup create my-server
mcauto backup restore my-server my-server-20261130-054001.zip
mcauto host status
```

| 能力 | 说明 |
|---|---|
| 崩溃自动重启 | 区分崩溃与手动停止；崩溃等 `restart_delay` 秒再起，每小时上限 `restart_burst` 次 |
| 定时重启 | 分档 `say` 公告（300/180/120/60/30/15/10/5 秒），重启前自动备份 |
| 自动备份 | 只压世界和配置，**不压 mods**（一个整合包 mods 就 180 MB）；保留最新 K 份 |
| 热备 | 运行中也备：`save-off` → `save-all flush` → zip → `save-on`；`save-on` 失败会明确喊你手动执行 |
| 还原 | 运行中拒绝；还原前自动备份一份「还原前快照」；zip 备注记录触发原因 |
| 内存看门狗 | `mem_limit_mb` 超限自动重启（默认关，整合包泄漏时再开） |
| 定时命令 | 每天固定时间发控制台命令 |
| 控制台轮转 | 日志超 40 MB 下次启动时归档，留 5 份 |

备份在 `<实例目录>\backups\`，默认不进归档、不参与 mod 同步。

## 面板安全

`-PanelHost 0.0.0.0` 会让面板对局域网/公网可达，**必须**设访问令牌：

```powershell
[Environment]::SetEnvironmentVariable("MCAUTO_TOKEN", "<一串随机字符>", "Machine")
# 之后访问 http://ip:8412/?token=<同一串>，会自动种 cookie
```

没有 token 时任何人都能在面板里启动/停止服务器、发控制台命令、删实例。
更稳的做法是只监听 `127.0.0.1`，外面套 Nginx/Caddy + HTTPS + basic auth。

## 装完怎么开始

1. 打开 `http://127.0.0.1:8412`（局域网用 `http://<ip>:8412`）
2. 「发现」页搜整合包 → 点卡片 → 选版本/内存/端口 → 装（自动下 Java、套用上面的性能参数）
3. 「控制台」页看启动日志，看到 `Done (x.xxs)!` 就连上了
4. 「托管」页确认策略和备份（装完就会按标准策略跑）
5. 客户端连 `<ip>:25565`

命令行等价：

```powershell
$py = "<数据目录>\.venv\Scripts\python.exe"
& $py -m mcauto.cli install cobblemon-fabric --accept-eula --start
```

## 常见问题

| 现象 | 原因与处理 |
|---|---|
| 双击 cmd 一闪就没了 | 没提权成功。右键 → 以管理员身份运行 |
| `不是 64 位系统` 但明明是 64 位 | 已改为用 `[Environment]::Is64BitOperatingSystem` 判断，老版本才有这个误报 |
| pip 装依赖卡住/超时 | 加 `-Mirror aliyun`（或 `tsinghua`/`ustc`） |
| 启动报 `需要 Java 21，但已安装 27` | mcauto 会自动找/下正好那个主版本；手动修复：`mcauto java install 21` |
| 面板 401 | 设了 `MCAUTO_TOKEN`，访问时带 `?token=` |
| 服务器重启后没自启 | 用的是默认"登录时"触发；改装 `-AsSystem` |
| 整合包解压报路径太长 | 安装器已开 `LongPathsEnabled`，若被组策略覆盖需手动开 |
| 内存越跑越多 | 正常，MC 堆内不还给系统；看面板的"内存"卡片是否贴着上限，贴住就说明该加堆或减视距 |

## 手工卸载

```powershell
mcauto autostart remove
schtasks /delete /tn "\mcauto\panel" /f        # 保险
Remove-Item <数据目录> -Recurse                # 连存档一起删，谨慎
[Environment]::SetEnvironmentVariable("MCAUTO_HOME", $null, "Machine")
```
