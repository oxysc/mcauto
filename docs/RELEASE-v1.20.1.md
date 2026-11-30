# mcauto 1.20.1 — 自动更新真的能下下来了

## 三个真问题

| 症状 | 原因 | 现在怎么处理 |
|---|---|---|
| 查到新版本但"下载并准备安装"拿不到包 | Release 只挂了源码 zip，更新器认死 `mcauto-offline-*` 这一个名字 | 发布时同时挂离线包 + 源码 zip；更新器三级回退 |
| 下载卡在 20 秒超时 | 国内直连 `github.com/.../releases/download/...` 不通（实测超时，gh-proxy 1 MB/s） | `直连 → gh-proxy.com → ghproxy.net` 依次尝试，可用 `MCAUTO_UPDATE_MIRROR` 自定义 |
| 万一换上源码包，mcauto 直接起不来 | 源码 zip 里只有 `source/**` | `unpack()` 解完校验 `mcauto/__init__.py` 或 `mcauto.exe`，不合格直接报错，不写升级脚本 |

## 端到端验证（真跑，不是模拟）

```
假装当前版本 1.19.0 → 查 GitHub → 判定有新版本 1.20.0
  ok  找到安装包资产 mcauto-offline-1.20.0-windows-x64.zip（367,713,139 字节）
  ok  apply() 返回 ok（下载+解包 263.5 秒）
  ok  生成升级脚本 apply-update.cmd
  ok  新版解到独立目录（没直接覆盖当前安装）
  ok  解出来的目录确实是 mcauto
结果：全部通过
```

## 怎么用

1. 面板/客户端「设置 → 关于与更新」点 `检查更新`
2. 有新版本时点 `下载并准备安装`
3. **关掉 mcauto，双击包目录里的 `apply-update.cmd`**（Windows 换不掉正在运行的 exe）
4. 再看「关于与更新」，版本号应该变了

## 已知限制

- 不静默换包：服务器管理工具半夜自己换掉，出问题最难查。
- 换包会保留 `servers/ backups/ cache/ jdk/`（脚本只替换程序目录，不碰数据目录）。
- 首次下载 367 MB，走镜像大约 4~5 分钟。
