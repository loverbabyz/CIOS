---
title: 在 DSH Desktop 框架中运行 CIOS
subtitle: 桌面基座、可启停的工作台插件与四个成员席位
theme: blueprint
template: doc
lang: zh
---

## 在哪里体验

双击 CIOS.app。CIOS 专用 Profile 使用 DSH Desktop 原有的工作区。侧栏「CIOS 工作台」进入业务主面板。上方的「企业 · 复核人」「企业 · 分析员」「家庭 · 成员一」「家庭 · 成员二」分别保有独立登录会话。在工作台与 DSH 的其他面板之间切换，使用同一套侧栏导航。

已配置的企业域沿用 synthetic-reviewer 和 synthetic-analyst。首次安装会建立持续保存的家庭域，账号为 synthetic-alice 和 synthetic-bob。Dock 图标右键菜单「CIOS」可定位对应体验密码文件。选择「连接已有 CIOS 目录…」可沿用已有数据库。选择「初始化企业域…」并提供原版 Digital Key 0.5.0 wheel，可在新空间开通企业诊断。组件登记与授权仅绑定本域分析员，分析每一份日志还需单独授权。

## 默认插件

| 插件 | 在桌面上如何使用 |
|---|---|
| CIOS 桌面（`cios-desktop-shell`） | 向已启用的插件提供原生菜单注册服务。停用后仍可进入 DSH 桌面和恢复助手。 |
| CIOS 基座模型（`cios-platform-models`） | 在「设置 → 模型」选择默认模型，支持随包和已导入的 GGUF。 |
| CIOS 工作台（`cios-workbench`） | 用分段控件切换席位，登录后在首页提出目标，从「需要我处理」进入授权或验收。 |
| Codex 风格 0.1.0 | 左侧图标栏切换面板，旁边的工作区栏可展开和收起。[锁定源码](https://github.com/loverbabyz/dsh-ui-codex-style/tree/2da2e541d7e21298fe5692593e8bc129f33570b6) |
| 远程控制 0.2.11 | 点击「远程控制」，选择「同一 Wi‑Fi」，再点「开启远程连接」。在手机上扫码并在 Mac 确认配对。配对设备获得 DSH 桌面管理权限，可在此面板撤销。[锁定源码](https://github.com/loverbabyz/dsh-remote-control/tree/08eece18ef3832632c1445581500a24408ac423f) |

首次打开时表中插件按 Profile 装入，远程连接由用户开启。构建时根据 npm 锁文件校验两个外部插件及依赖，整个插件目录随应用签名。桌面启动时从包内加载。已有 CIOS Profile 首次升级时补入默认清单，保留个人 Cordis 补丁。后续启动沿用用户的启停和连接偏好。远程配对状态存于 CIOS 专用 DSH 目录。

## 框架与业务如何对接

工作台插件复用 DSH 的 `SegmentedControl`、`Button` 和工作区图标。席位切换支持方向键、Home 和 End。基座的「设置 → 通用设置 → 外观」同时控制席位导航和当前成员页面。

每个席位在独立的沙箱网页中完成登录、授权和签收。插件将基座的颜色、字体和明暗模式应用到当前本地域的工作台文档。重新登录或切换主题时重新应用。浏览器直接访问 `/workbench/` 时，同一份页面样式使用系统明暗偏好。两种入口共用原有的表单、报告与回执组件。

```flow
CIOS.app -> DSH 主进程: 按 Profile 的插件清单启动
DSH 主进程 -> Cordis Host: 启动并监控
Cordis Host -> 工作台插件: 装入启用的 bundle
工作台插件 -> CIOS 域服务: 按需启动所选域
DSH 主进程 -> DSH 客户端: 原生 preload 与认证传输
DSH 客户端 -> CIOS 主面板: sidebar.panellist 与 main
CIOS 主面板 -> 成员席位: DSH browser lease
成员席位 -> CIOS 域服务: 登录与逐次授权
```

| 模块 | 运行契约与职责 |
|---|---|
| 上游桌面框架 | 加载完整 DSH NEXT 2.0.24-next 的原始 lib/main.js。它管理单实例、窗口、原生菜单、Profile、Host 进程、认证协议、恢复界面和客户端引导。使用 Electron 44.7.0、DSH Harness 0.2.2-rc.5 和 Cordis 4.1.0。 |
| CIOS 启动器 | 建立专用 Profile，连接包内签名插件。启停使用 DSH 自带的恢复助手。启动器把控制权交给锁定版本的 DSH NEXT。Cordis 负责插件的启停。 |
| Cordis Host 插件 | 插件首次收到面板请求时确定工作区，按需初始化本地域。注入 webServer，注册 /cios/domains/status、/cios/domains/family 和 /cios/domains/enterprise。仅返回域可用性和回环工作台地址。并发请求复用同一域的启动过程。Host 卸载插件时关闭所管进程的标准输入。 |
| DSH 客户端插件 | 由 DSH 模块加载器装入，向 sidebar.panellist 注册导航项，向 main 注册业务面板。通过 DSH preload 的 browser.acquire 申请一个席位专用的沙箱视图。离开面板时释放视图，席位分区在本次桌面进程内保留。 |
| 工作台原生菜单 | 随包的 native.mjs 负责选择已有目录、导入固定摘要组件、定位体验密码文件。工作台激活时向 `ciosDesktopMenu` 注册菜单，模型插件独立注册模型相关操作。 |
| 成员首页 | 企业席位直接提交自然语言诊断目标。家庭席位输入协作目标并选成员，预览模型分工后才能发布。待办由当前身份的 mission-inbox 返回，授权和签收沿用原服务。 |
| CIOS 域服务 | 域服务就绪后输出实际监听端口。家庭与企业分别校验数据库迁移和本域密钥，每次请求按真实成员鉴权。成员密码、会话与日志由 CIOS 工作台处理。域服务在父进程管道关闭后退出。 |
| 三个诊断 Agent | 本机 Qwen 识别自然语言目标。分发 Agent 核对人员和工具许可。分析 Agent 调用 0.5.0 组件，验证 Agent 复算并核对原始证据。报告只有经复核人签收才获得回执。 |

DSH 的本机插件和本机系统账号属于受信边界。启用外部插件须考虑其本机代码权限。CIOS 域服务仍在工作台内执行成员许可、来源和版本检查。该设计保留 DSH 自带的会话、工作区和插件管理能力；本轮验收的自然语言入口位于 CIOS 主面板。

## 桌面本身如何作为插件运行

`cios-desktop-shell` 是普通的 DSH bundle。Cordis 在它激活时提供 `ciosDesktopMenu` 服务。模型插件和工作台通过可选注入分别注册菜单。停用桌面插件会撤销所有 CIOS 原生菜单，DSH 自带的桌面、恢复助手和两个业务插件仍可使用。模型设置卡、默认值和 GGUF 提供方分别通过官方设置 slot、Host 设置服务与 LLM 适配器完成注册。

```flow
DSH Profile -> Cordis Host: 装入已启用的插件
Cordis Host -> CIOS 桌面插件: 提供菜单注册服务
CIOS 模型插件 -> CIOS 桌面插件: 注册模型配置和导入操作
CIOS 工作台插件 -> CIOS 桌面插件: 注册工作区与席位操作
CIOS 桌面插件 -> Dock 右键菜单: 转交当前启用的包名
CIOS 模型插件 -> DSH 设置页: 注册基座默认模型
```

Electron 启动器负责隔离 Profile、进入上游主进程和连接 macOS 菜单。原生适配层接收当前 Host 登记的包名，从签名应用内读取对应处理器。Host 退出会关闭本机连接并移除菜单。文件路径、命令和凭据均不经这条连接传递。原生菜单是 CIOS 的 macOS 扩展，插件配置和启停沿用 DSH 的机制。

在恢复助手的「插件管理」停用 `cios-platform-models` 并重启，默认模型配置卡和离线模型菜单退出。工作台仍可访问已有成员空间，依赖该插件的离线推理暂停。重新启用后可以回读上次所选模型。已有 Profile 升级仅补入新的桌面插件，保留原先停用的项目。

## 插件启停与旧版升级

工作台包位于签名应用的 default-plugins/node_modules/cios-workbench。包内清单声明 Cordis 补丁和 DSH 客户端入口。主面板注册成功后才选中工作台。Profile 链接到这份只读源码。成员登录态、数据库、密钥和回执保存在各自的本机空间。

从 macOS 菜单「DSH NEXT」打开「恢复助手…」，在「插件管理」找到 cios-workbench，点「禁用」，再点「退出并重启」并确认。基座可继续使用 Codex 侧栏和远程控制。停用期间，CIOS 侧栏项、企业和家庭域路由、原生业务菜单均退出。通过同一入口点「启用」并重启后，成员登录原空间即可回读回执。

0.1 生成的默认注册项会迁移到 bundle 清单，旧插件目录留作备份。手工改过注册补丁的旧 Profile 继续由个人 Cordis 补丁控制。每次打开应用都会重新定位签名包，数据库无需迁移。

### 对照上游的实现依据

| 上游机制 | CIOS 的接法与验证 |
|---|---|
| DSH Desktop v2.0.24-next | 使用原生恢复助手切换 bundle。它先停 Host，再在 Profile 锁内变更清单。Workbench 的 macOS 菜单是本基座随包签名的适配层。[版本绑定](https://github.com/anywhere-labs/dsh-desktop/blob/1224167a8b480cbdd143197051a60bcb9039d7d8/upstream.json#L12-L17) · [恢复助手](https://github.com/anywhere-labs/dsh-desktop/blob/1224167a8b480cbdd143197051a60bcb9039d7d8/dsh-desktop-next/src/recovery.ts#L139-L192) · [插件开发约定](https://github.com/anywhere-labs/dsh-desktop/blob/1224167a8b480cbdd143197051a60bcb9039d7d8/docs/plugin-development.md#L5-L16) |
| DeepSeek Harness 0.2.2-rc.5 | 先应用 bundle，再应用个人补丁和启动器补丁。因此需要同时核对最终服务路由与客户端导航。工作台在主面板完成注册时选中它，卸载时释放路由及所管进程。[Profile 顺序](https://github.com/deepseek-ai/deepseek-harness/blob/9c2670d3bce5275e0d1610272958121af87787bb/packages/boot/app-boot/src/profile.ts#L5-L18) · [布局服务](https://github.com/deepseek-ai/deepseek-harness/blob/9c2670d3bce5275e0d1610272958121af87787bb/packages/client/ui-layout/src/client/service.ts#L60-L77) · [路由注册与解绑](https://github.com/deepseek-ai/deepseek-harness/blob/9c2670d3bce5275e0d1610272958121af87787bb/packages/host/webserver/src/index.ts#L438-L453) |
| 授权范围 | 桌面 Profile 选择可加载的程序。CIOS 由各域单独校验登录身份、日志授权和签收版本。[Harness 网关资源](https://github.com/deepseek-ai/deepseek-harness/blob/9c2670d3bce5275e0d1610272958121af87787bb/packages/api/gateway/src/access.ts#L20-L38) |

## 验收一份合成诊断

1. 选「企业 · 复核人」，以 synthetic-reviewer 登录。进入「工作台首页」。若加入多个空间，先选择本次协作空间。
2. 在「诊断目标」填写「请从手机钥匙连接记录中找出超时线索，交给我复核」，点击「提交诊断目标」。等待工作台显示分发记录。
3. 切到「企业 · 分析员」，以 synthetic-analyst 登录。从首页「需要我处理」点「去处理」，选择随包合成日志并授权。
4. 切回复核人席位，刷新报告。核对 2 个事件、1 个会话、DKRA-IOS-001（L1）和独立验证结果。签收后双方展开回执，可见相同的报告版本。
5. 在恢复助手内禁用工作台并重启，再启用并重启。登录原复核席位，进入「协作目标」并打开报告，核对签收版本。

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
