# client —— mcauto 的原生客户端（Rune）

这个目录是面板的**原生渲染版**前端：不跑浏览器，用 Rune 直接开窗口、走本地面板的 HTTP 接口
（默认 `http://127.0.0.1:8413`）。后端仍然是 `mcauto/web.py`，一行没改。

## 为什么这么放

Rune 目前是**预发布**框架，官方要求用 `git`/`rev` 依赖，并且必须在**自己的工作区根**再写一遍
`[patch.crates-io]`（它带了几处上游补丁的 vendor 分支，cargo 不会从依赖里继承 patch）。
所以：

- 仓库里只放 `src/`、`shim/`、`Cargo.toml`——**不塞 Rune 的 56 MB 源码**；
- 构建时把 Rune 检出到 `mcauto/` 的**同级**目录，路径是 `../rune`（`Cargo.toml` 里写的是
  `../../rune/...`，因为 this crate 在 `mcauto/client/`）。

## 准备 Rune 源码

```bash
# 钉死这个 rev，别跟 dev 头
REV=17d203e4f5263766a4231e181676bd3ada90186e
# 只会用到 crates/ 与 vendor/ 两棵子树（约 56 MB）
python mcauto/client/fetch_rune.py --rev $REV --out ..\rune
```

`fetch_rune.py` 说明：GitHub 的 tar/zip 端点在部分网络下会 `IncompleteRead`，所以脚本走
`api.github.com` 的 git tree + `raw.githubusercontent.com` 逐文件下载，并用 **git blob sha1**
当场校验每个文件。

## 编译

```powershell
# 关键：这台机器没有 MSVC 的 cl.exe，stacker 的 build.rs 会失败 -> shim/stacker 顶上
cargo build --release --manifest-path mcauto/client/Cargo.toml
# 产物 mcauto/client/target/release/mcauto-client.exe
```

GNU/Linux 同理（`stacker` shim 与平台无关）。

## 界面

- 左侧服务器列表，右侧「刻度栏」页签（控制台/整合包/玩家/插件/工具/托管/设置/发现/任务/信息）
- 全部样式取 Rune 的 token（`tok::theme`/`space`/`radius`/`type_*`）+ `continuous_corners()`
  （苹果 squircle）、`backdrop_blur` 镜面玻璃、`linear_gradient` 金属渐变
- 六套配色：`MCAUTO_CLIENT_PALETTE=镜面|极光|樱雾|森野|琥珀|石墨`
- 无人值守自测：`--snap out.png --size 1180x760 --scale 2 [--scene demo|empty|stopped|tabs]`
