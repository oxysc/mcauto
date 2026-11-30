# mcauto 1.20.0 — 自动更新走通，README 与截图重做

## 自动更新（这一版的重点）

之前"能查到新版本"但点不动，这一版把整条链子补齐：

1. 面板启动 → 后台线程问一次 GitHub Releases（带 6 小时缓存，绝不挡首屏）
2. `GET /api/update` 返回 `current / latest / newer / notes / auto_update`
3. 客户端「设置 → 关于与更新」：`检查更新`、`下载并准备安装`
4. 下载到 `.mcauto-update/`，包目录生成 `apply-update.cmd`
5. **关掉 mcauto，双击 `apply-update.cmd`** 完成替换（Windows 换不掉正在运行的 exe）

策略：`auto_update`（`off` / `notify` 默认 / `download`），落在 `config.json`，可用 `POST /api/update/policy` 改。

## 修掉的三个真问题

| 问题 | 表现 | 原因 |
|---|---|---|
| `/api/datadir`、`/api/memory/balloon` 500 | 客户端两张卡永远"还没拿到" | handler 里把 `settings` 当函数调；`memory` 模块没导入 |
| 面板起不来 | `NameError: Body` | 加了带 body 的 POST 路由，但没导入 `fastapi.Body` |
| 语法错误 | `_start_update_probe(settings)` 落在 `def serve(` 签名中间 | 插入点算错，改到 `create_app` 里 |

## 文档

README 重排为「定位 → 上手 → 界面 → 功能 → 命令 → 原理 → 限制 → FAQ」，12 张截图全部用 v1.20.0 原生客户端重拍（1180 宽）。

## 验证过什么

- `GET /api/update` / `/api/datadir` / `/api/memory/balloon` 三个接口在真机上 200
- `_verify_memory.py` 全绿（版本 1.20.0）
- 客户端九个页签 + 一键开服弹窗逐个出图

## 已知限制

- 自动更新只做"下载 + 准备脚本"，不静默换包（服务器管理工具半夜换自己是最难排查的事故）。
- 气球逻辑仍未在真实 VM 上验证。
