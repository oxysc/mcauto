# mcauto VPS 部署手册

这份文档对应实测环境：Windows 11 上装 `Cobblemon Official Modpack [Fabric] 1.8.4`
（MC 1.21.1 / Fabric 0.20.1）、Paper 1.21.11 build 132，全部跑通，
再把同一套流程搬到 Linux VPS。命令在两边一致，差别只有 systemd 那一层。

---

## 0. 先说清楚它怎么"自动化"

| 你想要的 | 对应命令 / 机制 |
|---|---|
| 自动爬取整合包 | `mcauto crawl` / `mcauto search`（打 Modrinth v2 API，本地再筛服务端兼容） |
| 一键装整合包 + 服务端 | `mcauto install <slug> --accept-eula`（自动选版本、备 Java、装加载器、只装服务端那部分 mod） |
| 自动更新到新版整合包 | `mcauto update <名字>`，加 `systemd` timer 就是全自动 |
| 开机自启 | `mcauto@.service` 模板单元 |
| 远程管理 | `mcauto web`（默认只听 127.0.0.1，配 Nginx 反代 + HTTPS） |
| 关服不丢档 | `mcauto stop` 走 RCON 的 `stop`，等 `All dimensions are saved` |

---

## 1. VPS 规格要求

| 项目 | 最低 | 建议 |
|---|---|---|
| 内存 | 4 GB（1.21 整合包开 4G 堆 + 系统） | **8 GB**（能开 6G 堆，Cobblemon 这类 36 mod 的包建议 6G） |
| 磁盘 | 20 GB | 40 GB 以上（一个整合包实例实测占 183 MB mod + ~700 MB 世界/缓存，多实例叠加） |
| CPU | 2 核 | 4 核（区块生成、mod 世界生成吃单核） |
| 系统 | Debian 12 / Ubuntu 22.04+ | 同左 |
| 出网 | 要能访问 `api.modrinth.com`、`cdn.modrinth.com`、`meta.fabricmc.net`、`fill.papermc.io`、`api.adoptium.net`、`piston-meta.mojang.com` | 国内机器访问 Modrinth 可能不稳，见第 6 节 |

> 注意 `maven.neoforged.net` 在我这台机器上直接连接超时（WinError 10060），
> 所以 NeoForge 的下载走 `maven.creeperhost.net` 镜像优先、官方源兜底。
> 如果你的 VPS 反过来（creeperhost 不通），`mcauto/config.py` 里两个地址换个顺序就行。

---

## 2. 装上

```bash
# 把整个目录传上去（scp / rsync / git 都行）
scp -r mcauto root@your-vps:/root/

ssh root@your-vps
cd /root/mcauto
bash deploy/install.sh
```

`install.sh` 做 6 件事：装 `python3-venv` → 建 `mc` 用户和 `/srv/mcauto` →
venv 里 `pip install .[web]` 并软链 `/usr/local/bin/mcauto` →
把 `/home/mc/.mcauto` 软链到 `/srv/mcauto` → 装 `mcauto@.service` → 打印用法。

想换用户/路径：

```bash
MC_USER=mc2 MC_HOME=/data/mc bash deploy/install.sh
```

验证：

```bash
su - mc
mcauto --version        # mcauto 1.0.0
mcauto java list        # VPS 上通常只有一个系统 java，甚至是空的
mcauto config show
```

---

## 3. 装第一个整合包

```bash
su - mc

# 先看看有什么（只列服务端能装的）
mcauto search --server-only --sort downloads --limit 20
mcauto search 优化 --server-only

# 装一个好服
mcauto install cobblemon-fabric --accept-eula --memory 6G --start
```

`install` 的 6 步流水线（每一步都会打印）：

1. `[1/6]` 查 Modrinth，若是纯客户端包（`server_side=unsupported`）直接拒绝
2. `[2/6]` 选版本：默认取最新 release，`--stable-only` 时跳过 beta/alpha
3. `[3/6]` 下 `.mrpack` 到 `~/.mcauto/cache`（同一版本第二次不会重下）
4. `[4/6]` 备 Java：**按整合包要求的"正好"那个主版本**，没有就自动
   从 Adoptium 下 Temurin 到 `~/.mcauto/jdk/<major>/`
5. `[5/6]` 装加载器（Fabric / Forge / NeoForge / Paper / Purpur，见第 5 节）
6. `[6/6]` 只铺服务端需要的 mod（`env.server != unsupported`），
   解 `overrides/` 与 `server-overrides/`，覆盖文件，报「N 个文件 / X MB」。

`--dry-run` 只解析不落盘，先看看会装什么。

常用参数：

```bash
mcauto install <slug> --accept-eula          # 默认内存/端口
mcauto install <slug> --memory 6G --port 25577
mcauto install <slug> --version <版本号>      # 锁定某个整合包版本
mcauto install <slug> --mc 1.21.1 --loader fabric   # 明确指定
mcauto install <slug> --workers 16           # 下载线程
mcauto install <slug> --name my-server       # 实例目录名（默认用 slug）
```

---

## 4. 开机自启（systemd）

一个实例 = 一个模板单元，`@` 后面就是实例名：

```bash
systemctl enable --now mcauto@cobblemon-fabric
systemctl status mcauto@cobblemon-fabric
journalctl -u mcauto@cobblemon-fabric -f       # 服务端 stderr / 生命周期
mcauto logs cobblemon-fabric -f                # Minecraft 自己的日志
```

`mcauto@.service` 是 `Type=forking` + `PIDFile=/srv/mcauto/servers/%i/mcauto.pid`，
`ExecStart` 用 `mcauto start %i --no-wait`（不在 systemd 里等启动完成，避免超时判定失败），
`ExecStop` 用 `mcauto stop %i`（优雅关服，保存所有维度）。

---

## 5. 加载器支持情况（都是实测过的下载地址）

| 加载器 | 安装方式 | 备注 |
|---|---|---|
| Fabric | `meta.fabricmc.net` 的 `.../{mc}/{loader}/{installer}/server/jar` | ⚠️ **必须带 installer 段**，`.../{mc}/{loader}/server/jar` 是 404 |
| NeoForge | `maven.creeperhost.net` 镜像 → `maven.neoforged.net` 兜底 | 官方 maven 在部分网络不通；1.20.1 走 `net/neoforged/forge`，之后走 `net/neoforged/neoforge` |
| Forge | `maven.minecraftforge.net` | 跑 `installer.jar --installServer` 生成 `unix_args.txt` |
| Paper | `fill.papermc.io/v3` | ⚠️ **api.papermc.io/v2 已 410 Gone**；下载 URL 必须用接口给的 `downloads["server:default"].url`，自己拼 `fill-data` 路径会 404 |
| Purpur | `api.purpurmc.org/v2/purpur` | `/latest/download` 直链 |
| Vanilla | `piston-meta.mojang.com` | |
| Quilt | — | 明确不支持，会直接报错，不会装半截 |
| Arclight / Mohist | — | 不在支持列表 |

Paper 的启动参数优先用官方 v3 接口给的 `flags.recommended`（Aikar 风格），
拿不到才退回内置那份。**Paper 26.x 要 Java 25+，1.21.11 要 Java 21+**，
`mcauto` 会自己按 MC 版本算。

---

## 6. 网络 / 镜像（国内 VPS）

Modrinth 的 API 和 CDN 在国内时不稳，能做的事：

```bash
# 1) 加大重试和超时（默认 4 次退避，可改）
mcauto config set download_workers 4      # 线程少一点反而不容易被掐

# 2) 先在有速度的机器上把 mrpack 下好，scp 上去
mcauto install <slug> --dry-run           # 看到版本号
#    然后：mcauto inspect /path/to/xxx.mrpack  确认内容
mcauto install <slug>                     # 缓存已在 ~/.mcauto/cache 就秒装

# 3) 给 pip / 系统走代理（只影响装 mcauto 本身）
export https_proxy=http://127.0.0.1:7890
```

TLS 有个坑已经处理过：`cdn.modrinth.com` 在某些 Python 上会报
`CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate`
（而 `api.modrinth.com` 正常）。`mcauto.http.context()` 优先加载 `certifi`
自带的 CA 包解决；没装 certifi 就退回系统默认。

---

## 7. 网页面板（远程管理）

```bash
mcauto web                       # http://127.0.0.1:8412
mcauto web --host 0.0.0.0        # 放公网（先设令牌！）
```

**必须**先设访问令牌，否则任何能连到端口的人都能启停/删除你的服务器：

```bash
export MCAUTO_TOKEN=$(python3 -c "import secrets;print(secrets.token_urlsafe(24))")
echo "MCAUTO_TOKEN=$MCAUTO_TOKEN" >> /etc/mcauto.env   # systemd 里 EnvironmentFile 用
mcauto web --host 0.0.0.0
# 打开：http://your-vps:8412/?token=<那个令牌>
```

更推荐不直连，用 Caddy 自动 HTTPS：

```caddyfile
mc.example.com {
    basicauth {
        admin $2a$14$<bcrypt 哈希，用 caddy hash-password 生成>
    }
    reverse_proxy 127.0.0.1:8412
}
```

面板能力：实例列表/启停/重启、实时日志、RCON 命令框、
搜索并安装整合包、装纯净服务端、看后台任务进度、一键更新。

---

## 8. 自动更新（爬虫 → 更新 → 重启，全自动）

```bash
install -m 644 deploy/mcauto-update@.service deploy/mcauto-update@.timer /etc/systemd/system/
systemctl daemon-reload

# 每周一 04:30 检查一次（±30 分钟随机抖动），有新版就 停→更新→起
systemctl enable --now mcauto-update@cobblemon-fabric.timer
systemctl list-timers 'mcauto*'
journalctl -u mcauto-update@cobblemon-fabric -n 50
```

手动跑一次看效果：

```bash
mcauto update cobblemon-fabric --accept-eula     # 打印 added/changed/removed
mcauto update cobblemon-fabric --version 1.8.3   # 回退到指定版本
```

`update` 会先核对 MC 版本和加载器没变（变了就拒绝并让你重装），
算出 diff（新增/变更/移除），移除的 mod 会真的从 `mods/` 删掉，
避免"旧版 mod 残留把新包搞崩"这个最常见的翻车方式。

---

## 9. 日常运维

```bash
mcauto list                      # 所有实例 + 运行状态
mcauto status <名字>             # 含完整启动命令、内存、端口、最近日志
mcauto logs <名字> -f            # 跟随日志
mcauto cmd <名字> list           # 走 RCON 发命令，不占 stdin
mcauto cmd <名字> say 服务器 5 分钟后重启
mcauto restart <名字>
mcauto stop <名字>               # 优雅关服（RCON stop → 等 → taskkill/SIGTERM → SIGKILL）
mcauto remove <名字> --keep-files   # 删实例登记，保留世界和 mods
```

**备份**只需要打包 `servers/`：

```bash
tar czf /backup/mc-$(date +%F).tar.gz -C /srv/mcauto servers
```

正在运行时打包会得到不一致的世界文件，稳妥做法是先 `mcauto stop` 再备份再起，
或者装个 `save-off` / `save-all` 再拷：

```bash
mcauto cmd <名字> save-off
mcauto cmd <名字> save-all flush
rsync -a --exclude='*.lock' /srv/mcauto/servers/<名字>/ /backup/<名字>/
mcauto cmd <名字> save-on
```

---

## 10. 排查表

| 现象 | 原因 | 处理 |
|---|---|---|
| `将 'Java ...' (java) 27 替换为 21 版本` + `FormattedException` | mod 把 Java 主版本写成硬依赖，装更高的版本反而被拒 | 已修：`find_java(exact=True)` 优先取"正好"那个版本，缺失时自动下 Temurin |
| 启动后立刻 `You need to agree to the EULA` | 启动时没带 `--accept-eula`，且实例没记录过同意 | 已修：同意状态存在实例 `mcauto.json` 的 `eula_accepted`，不会回退 |
| 报"已在后台启动"但 `cmd`/`list` 连不上 | 旧版会扫到上一次运行残留的 `Done (…)!`，假启动成功 | 已修：`wait_ready` 只扫描启动后新写入的日志字节 |
| `RCON 不可用（未启用或密码不对）` | 实例没生成 RCON 密码，或端口被占 | `mcauto status` 看 `rcon.port`；端口冲突就 `--port` 换一个 |
| `CERTIFICATE_VERIFY_FAILED` | 缺根证书 | `pip install certifi`（默认依赖里已有） |
| `fill.papermc.io` 返回 410 / 自己拼的 URL 404 | v2 下线；v3 必须用接口给的 url | 已修：只信 `downloads["server:default"].url` |
| Fabric `.../server/jar` 404 | 少了 installer 段 | 已修：URL 带 `{installer}` |
| 装完 mod 但服务器崩 | 客户端专属 mod 被塞进去了 | `mcauto` 只装 `env.server != unsupported`；仍有问题看 `logs/latest.log` 的 mod 名 |

---

## 11. 卸载

```bash
systemctl disable --now 'mcauto@*' 'mcauto-update@*.timer'
rm -f /etc/systemd/system/mcauto*.service /etc/systemd/system/mcauto*.timer
rm -f /usr/local/bin/mcauto
userdel -r mc            # 连带 /home/mc
rm -rf /srv/mcauto       # 世界和存档也一起删，注意先备份
```
