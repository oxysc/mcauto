## mcauto v1.8.1 — 截图脱敏

<img src="https://raw.githubusercontent.com/woduofen-cloud/mcauto/main/docs/images/tunnel.png" alt="公网页" width="100%">

这个版本只做一件事：**把我自己机器上的信息从文档截图里清干净**。功能一行没动。

### 修掉

- 文档模式（`MCAUTO_DOCS=1`）下「公网」页仍显示**真实主机名**：`api_system` 早就换成了 `demo-server`，
  但 `tunnel.detect()` 返回的 `hostname` 还是原值——公网页读的是后者。现在一并脱敏。
- 内网地址占位值从 `192.168.1.10` 换成 **`192.0.2.10`**（RFC 5737 TEST-NET-1）。原来那个值看着
  就是一个普通家用网段，读者分不清是示例还是真地址。
- 主板型号在文档模式下显示为 `台式机主板（文档模式已隐去型号）`。型号 + 主机名组合起来的定位能力
  比想象中强，而它对演示毫无价值。

### 没变

- 正常使用（不设 `MCAUTO_DOCS`）时，内网地址、公网地址、主机名全部照实显示——这些是运维要看的信息。
- 其余所有功能与 v1.8.0 相同。

### 安装

```bash
pip install "mcauto[web] @ https://github.com/woduofen-cloud/mcauto/archive/refs/tags/v1.8.1.tar.gz"
```

Windows 用户下附件 `mcauto-win-1.8.1.zip`，解压后右键 `Setup-Mcauto.cmd` → 以管理员身份运行。

---

附件：`mcauto-win-1.8.1.zip`
