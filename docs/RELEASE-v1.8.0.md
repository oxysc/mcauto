## mcauto v1.8.0 — 开服体检

这一个版本只解决一件事：**服务器开不起来、朋友连不进来的时候，先说清楚为什么，再给你一个按钮。**

![开服体检](https://raw.githubusercontent.com/woduofen-cloud/mcauto/main/docs/images/doctor.png)

### 新增

- **「体检」页签 + `mcauto doctor` 命令**：四组检查（启动 / 连通 / 性能 / 内容），每条都给
  「为什么是这样」「怎么改」「能不能一键改」。评分 `100 - 错误×25 - 警告×7`。
- **一键修**：同意 EULA、换到精确匹配的 Java、`server-ip` 改 `0.0.0.0`、端口与 `server-port`
  对齐、开 RCON 并生成密码、堆改到建议值、换 G1+Aikar 参数、调视距、关正版验证、开内存看门狗、
  启动穿透、立刻备份、把纯客户端 mod 改名 `.client-only`、换一个空闲端口。
- 运行中修「堆 / JVM / EULA」这类要重启才生效的项，会返回 409 并说明原因，而不是改完让你自己
  发现没生效。

### 修掉

- **点不进坏掉的服务器**：实例启动参数为空时 `GET /api/instances/{name}` 会 500，而这种情况恰恰
  最需要打开体检。现在读不出命令行就返回空串，页面照常打开。
- **三处体检误报**：加载器那句 `you can ignore this message` 的 `ClassNotFoundException` 被当成
  致命错误；崩溃关键词在普通日志里误匹配；把上周那次旧故障当成现在的病（现在只从最后一次启动看起）。

### 说明

体检做不了外网连通性测试——那需要另一台机器。它能告诉你「有没有公网 IP、穿透有没有起来、内网
通不通」，最后那一步还是要拿手机或朋友连一次才算数。

### 安装

```bash
pip install "mcauto[web]"        # 首次
pip install -U "mcauto[web]"     # 升级
```

Windows Server 用户下载下面的 `mcauto-win-1.8.0.zip`，解压后右键 `Setup-Mcauto.cmd`
以管理员身份运行。

**附件：`mcauto-win-1.8.0.zip`（39 个文件，含九步部署脚本与 Windows 部署文档）**
