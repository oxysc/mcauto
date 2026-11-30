# mcauto 1.18.0 — 刹车、卸载、体检、跑分

## 这一版做了什么

- **全部停止 / 恢复托管**：`POST /api/stop-all` 写 `supervisor.paused`、逐个停服、清残留 java；`POST /api/resume` 恢复。
- **卸载**：`mcauto uninstall [--purge-data]`、包内 `uninstall.cmd` / `uninstall.sh`、客户端「设置 → 卸载」。
  脚本等本进程退出后再删目录；默认保留存档与备份。
- **体检**：`GET /api/instances/{name}/diagnose` + `POST .../diagnose/fix`；客户端「工具」页显示评分与问题。
- **启动报错清单**：`crash.audit()` 逐条扫日志，13 类问题各有原因与修法；`GET /api/instances/{name}/startup-audit`。
- **跑分**：`GET /api/geekbench` / `POST /api/geekbench/run`，Linux 走 LeGeekbench 官方脚本，Windows 明确说不支持并指向自带跑分。

## 怎么用

Windows：解压 → `Setup-Offline.cmd` → 双击 `mcauto.exe`。卸载：双击 `uninstall.cmd`。
Linux：`sh install-offline.sh` → `sh mcauto-launch.sh`。卸载：`sh uninstall.sh`。
