# mcauto 上手教程（1.22.4）

从「什么都没有」到「服务器在跑、朋友能连上」，三条路线挑一条走就行：

| 场景 | 用哪个 | 耗时 |
|---|---|---|
| 自己的 Windows 电脑，想开个服和朋友玩 | `mcauto-1.22.4-onefile.exe` | 3 分钟 |
| 一台 Linux VPS，想 7×24 挂着 | `mcauto-1.22.4-linux-x86_64` | 5 分钟 |
| 完全没有外网，内网/离线装机 | `mcauto-offline-1.22.4-*.zip/tar.gz` | 10 分钟 |

---

## 一、Windows：单文件

1. 下载 `mcauto-1.22.4-onefile.exe`，放到一个**不会被清理的目录**（比如 `D:\mcauto`），双击。
2. 第一次会依次做：检测包 → 准备内嵌 Python → 装面板依赖 → 部署 mcauto → 准备 Java → 起面板 → 开浏览器。
   每一步都有回执，卡住会红着一张卡片告诉你是哪一步、为什么。
3. 面板起来后：
   - **要装整合包**：`发现` → 搜索 → 安装；
   - **只要纯净服**：右上角 `新建服务器` → 选 paper / purpur / vanilla → 选 MC 版本 → 起。
4. 内存别乱填：5 GB 堆对 10 人以内的原版/轻量整合包够用；填 `6G` 或 `6144` 都行，裸数字按 MB 算。

**数据在哪**：`%LOCALAPPDATA%\mcauto`（设置页「数据目录」可以整体搬走，连存档一起）。

---

## 二、Linux：单文件

```bash
chmod +x mcauto-1.22.4-linux-x86_64
./mcauto-1.22.4-linux-x86_64
```

第一次运行会解压到 `~/mcauto/mcauto-offline-1.22.4-linux-x64`（可以用 `MCAUTO_HOME` 改位置），
建一个只属于它的 venv，然后给出文字菜单：

```
1) 窗口 —— 原生渲染，需要显卡
2) 网页 —— 浏览器里开面板
3) 终端 —— 纯文字
4) 只检测环境
q) 退出
```

- **没有终端**（systemd、nohup、CI）时不会卡在菜单上，直接走网页模式。
- 只想确认环境能不能跑：`./mcauto-1.22.4-linux-x86_64 --check`，跑完打印结论并返回 0/1，不起服务。
- 面板只监听 `127.0.0.1:8413`。要在自己电脑上开：

```bash
ssh -N -L 8413:127.0.0.1:8413 root@<你的服务器>
# 然后本机浏览器开 http://127.0.0.1:8413
```

**装成系统服务**（开机自启、崩了 systemd 拉起来）：

```bash
tar xf mcauto-offline-1.22.4-linux-x64.tar.gz
cd mcauto-offline-1.22.4-linux-x64
sudo sh install-offline.sh          # 装到 /opt/mcauto + 注册 mcauto@.service
sudo systemctl enable --now mcauto@我的服
```

---

## 三、让朋友连进来

### 有公网 IP 的云服务器

1. 面板 → 新建服务器，端口用 `25565`（或随便一个）；
2. 云厂商安全组放行这个端口（**只放行需要的端口和来源 IP**）；
3. 朋友在「多人游戏 → 直接连接」里填 `<公网IP>:25565`。

### 家里宽带（没有公网 IP）

面板「公网」页给了六种方案，最省事的是 **playit.gg**：装上它的客户端，拿到一个
`xxx.playit.gg` 域名，朋友直接连域名，不用装任何东西。

> 顺带一句：有些云厂商做的是端口映射（比如内网 25565 映射到公网 29250），
> 那朋友要连的是**映射后的端口**，不是 25565。

### 发给朋友一个「一键连」的文件

仓库里 `remote-shortcuts/_bootstrap.ps1` 能生成一个自包含的 `.cmd`：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\_bootstrap.ps1 `
  -ServerHost 你的域名 -SshPort 22 -McAddr 你的域名:25565
```

生成的那个文件发给谁，谁双击就能：配免密（只输一次密码）→ 起隧道 → 连面板 → 开服 →
在桌面落三个快捷方式（面板 / 远程桌面 / Minecraft 直连）。

---

## 四、升级

- 面板「设置 → 关于与更新」会显示当前 / 最新版本，点「检查更新」立刻查一次。
- 数据源是 GitHub Releases（`woduofen-cloud/mcauto`）的最新版；6 小时缓存，避免撞 GitHub 限流。
- 点「下载并准备安装」会把新包下到 `.mcauto-update/`，并在包目录写一个 `apply-update.cmd`：
  **关掉 mcauto 之后双击它**完成替换（Windows 换不掉正在运行的 exe）。
- 命令行等价物：`mcauto upgrade`。

---

## 五、出问题了先看这三处

| 现象 | 先看哪 |
|---|---|
| 起不来 / 秒退 | 面板「工具 → 启动过程有没有报错」，或 `mcauto audit <名字>` |
| 玩家连不上 | 面板「体检」（连通那组会告诉你端口有没有监听、公网能不能穿） |
| 内存/卡顿 | 「工具 → 内存账本」看堆是真的用了还是被钉住了；`mcauto bench` 跑个分留底 |

日志在 `<数据目录>/servers/<实例>/logs/latest.log`；面板自己的日志在 `<数据目录>/panel.log`。
