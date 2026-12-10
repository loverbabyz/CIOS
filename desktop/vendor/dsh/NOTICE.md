# DSH Desktop 框架来源

CIOS 使用 Anywhere Labs 发布的 DSH Desktop NEXT v2.0.24-next（Apple Silicon）。原始应用归档 SHA-256 为 `ea5ffb0b6a75326e1855bfb5322c79eaa46d7d3a7689d758b69dc94c3425f84b`。构建时检查原发行版签名，使用原始 app.asar、配套的 app.asar.unpacked 及 runtime。Electron 固定为 44.7.0，与该版 DSH 的原生 Host 依赖相匹配。DSH Harness 为 0.2.2-rc.5，Cordis 为 4.1.0。

CIOS 启动器建立专用 Profile 后进入发行版原有的 lib/main.js。原有主进程、预加载、认证传输、Host、客户端模块装载与主面板系统共同运行。CIOS 代码通过独立的 Cordis Host 和 Web Client 插件接入。构建所需的第三方发行件由使用者从官方渠道取得，原始归档及其依赖沿用各自的许可证。

[官方发行版](https://github.com/anywhere-labs/dsh-desktop/releases/tag/v2.0.24-next) · [版本源码](https://github.com/anywhere-labs/dsh-desktop/tree/v2.0.24-next) · [DSH 项目 MIT 许可证](LICENSE)
