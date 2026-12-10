---
title: 在 DSH Desktop 框架中运行 CIOS
subtitle: 一个 Cordis Profile，四个成员席位，一套协作与验收规则
theme: blueprint
template: doc
lang: zh
---

## 在哪里体验

双击 CIOS.app。CIOS 专用 Profile 使用 DSH Desktop 原有的工作区。侧栏「CIOS 工作台」进入业务主面板。上方的「企业 · 复核人」「企业 · 分析员」「家庭 · 成员一」「家庭 · 成员二」分别保有独立登录会话。在工作台与 DSH 的其他面板之间切换，使用同一套侧栏导航。

已配置的企业域沿用 synthetic-reviewer 和 synthetic-analyst。首次安装会建立持续保存的家庭域，账号为 synthetic-alice 和 synthetic-bob。macOS 菜单「CIOS」可定位对应体验密码文件。选择「连接已有 CIOS 目录…」可沿用已有数据库。选择「初始化企业域…」并提供原版 Digital Key 0.5.0 wheel，可在新空间开通企业诊断。组件登记与授权仅绑定本域分析员，分析每一份日志还需单独授权。

## 三个默认插件

| 插件 | 在桌面上如何使用 |
|---|---|
| CIOS 工作台 0.1.0 | 点击侧栏「CIOS 工作台」，选择家庭或企业成员席位。 |
| Codex 风格 0.1.0 | 左侧图标栏切换面板，旁边的工作区栏可展开和收起。[锁定源码](https://github.com/loverbabyz/dsh-ui-codex-style/tree/2da2e541d7e21298fe5692593e8bc129f33570b6) |
| 远程控制 0.2.11 | 点击「远程控制」，选择「同一 Wi‑Fi」，再点「开启远程连接」。在手机上扫码并在 Mac 确认配对。配对设备获得 DSH 桌面管理权限，可在此面板撤销。[锁定源码](https://github.com/loverbabyz/dsh-remote-control/tree/08eece18ef3832632c1445581500a24408ac423f) |

首次打开时三个插件一起加载，远程连接由用户开启。构建时根据 npm 锁文件校验两个外部插件及依赖，整个插件目录随应用签名。桌面启动时从包内加载。已有 CIOS Profile 首次升级时补入默认清单，保留个人 Cordis 补丁。后续启动沿用用户的启停和连接偏好。远程配对状态存于 CIOS 专用 DSH 目录。

## 框架与业务如何对接

```flow
CIOS.app -> DSH 主进程: 加载独立 Profile
DSH 主进程 -> Cordis Host: 启动并监控
Cordis Host -> CIOS 域服务: 启动所选域
DSH 主进程 -> DSH 客户端: 原生 preload 与认证传输
DSH 客户端 -> CIOS 主面板: sidebar.panellist 与 main
CIOS 主面板 -> 成员席位: DSH browser lease
成员席位 -> CIOS 域服务: 登录与逐次授权
```

| 模块 | 运行契约与职责 |
|---|---|
| 上游桌面框架 | 加载完整 DSH NEXT 2.0.24-next 的原始 lib/main.js。它管理单实例、窗口、原生菜单、Profile、Host 进程、认证协议、恢复界面和客户端引导。使用 Electron 44.7.0、DSH Harness 0.2.2-rc.5 和 Cordis 4.1.0。 |
| CIOS 启动器 | 先建立专用 DSH 配置根和 cios Profile，保留 DSH base 与 web-app，注入 cios-workbench 插件。既有 Profile 的用户补丁保留。菜单处理用户选目录、导入固定摘要组件、定位体验账号。 |
| Cordis Host 插件 | 注入 webServer，注册 /cios/domains/status、/cios/domains/family 和 /cios/domains/enterprise。仅返回域可用性和回环工作台地址。并发请求复用同一域的启动过程。Host 卸载插件时关闭所管进程的标准输入。 |
| DSH 客户端插件 | 由 DSH 模块加载器装入，向 sidebar.panellist 注册导航项，向 main 注册业务面板。通过 DSH preload 的 browser.acquire 申请一个席位专用的沙箱视图。离开面板时释放视图，席位分区在本次桌面进程内保留。 |
| CIOS 域服务 | 域服务就绪后输出实际监听端口。家庭与企业分别校验数据库迁移和本域密钥，每次请求按真实成员鉴权。成员密码、会话与日志由 CIOS 工作台处理。域服务在父进程管道关闭后退出。 |
| 三个诊断 Agent | 本机 Qwen 识别自然语言目标。分发 Agent 核对人员和工具许可。分析 Agent 调用 0.5.0 组件，验证 Agent 复算并核对原始证据。报告只有经复核人签收才获得回执。 |

DSH 的本机插件和本机系统账号属于受信边界。启用外部插件须考虑其本机代码权限。CIOS 域服务仍在工作台内执行成员许可、来源和版本检查。该设计保留 DSH 自带的会话、工作区和插件管理能力；本轮验收的自然语言入口位于 CIOS 主面板。

## 验收一份合成诊断

1. 选「企业 · 复核人」，以 synthetic-reviewer 登录。在「协作目标」点「三个 Agent 协作诊断」。
2. 提交「请从手机钥匙连接记录中找出超时线索，交给我复核」。等待工作台显示分发记录。
3. 切到「企业 · 分析员」，以 synthetic-analyst 登录。从待办打开这份目标，选择随包合成日志并授权。
4. 切回复核人席位，刷新报告。核对 2 个事件、1 个会话、DKRA-IOS-001（L1）和独立验证结果。签收后双方展开回执，可见相同的报告版本。
5. 退出整个应用并重开，重新登录后可回读已经签收的报告。

## 从源码构建

在 Apple Silicon、macOS 26 或更新系统准备 Python 3.12（含 pip）、uv、Node.js（22.x 从 22.19 起，或 24 及更新版本）及 Xcode 命令行工具。下载 DSH NEXT v2.0.24-next 的官方 Apple Silicon 发行版，放在 /Applications/DSH NEXT.app 或用 CIOS_DSH_APP 指定位置。[官方发行版](https://github.com/anywhere-labs/dsh-desktop/releases/tag/v2.0.24-next)

```sh
npm --prefix desktop ci
npm --prefix desktop run build:mac -- --without-model
```

构建产物为 dist/CIOS-darwin-arm64/CIOS.app，内含完整 DSH 框架和 CIOS 的可迁移 Python。基础构建可使用家庭账户、个人资源和协作工作台。自然语言推理需要完整构建。

```sh
npm --prefix desktop run build:mac -- --model-assets /path/to/model-assets
```

模型目录包含 GGUF、许可证和六个固定摘要的推理 wheels。已有 CIOS 安装的 .local/inference 可直接使用。四个 CIOS 运行依赖可通过 --wheelhouse 指定离线目录。企业提供独立的 Digital Key wheel。构建工具检查 DSH 发行版签名及归档摘要，结束前对 CIOS.app 执行本机 ad-hoc 签名和严格校验。

在已安装 playwright-core 的环境，从仓库根目录复验。若模块位于共享运行时，将 NODE_PATH 指向其 node_modules。

```sh
node desktop/acceptance.cjs dist/CIOS-darwin-arm64/CIOS.app /path/to/digital_key_reliability-0.5.0-py3-none-any.whl
python3 -B desktop/test_launch.py
```

在有局域网的 Mac 上，给桌面验收命令加上 `--check-lan` 可在一次性配置中开启连接、检查二维码并关闭连接。

本次交付针对本地 Mac。Apple 公证、Windows、Linux 和实车诊断效果需独立验收。
