---
title: 企业域从零创建与双项目进展核对
subtitle: CIOS 0.7.4 · Apple Silicon 本机桌面 · P1
template: doc
theme: blueprint
lang: zh
---

## 打开本机示例

这台 Mac 上有两个企业工作区，都有名为 `synthetic-analyst` 的账号。按你要做的事情打开对应桌面。

| 要做的事 | 打开哪个启动器 | 本机分析员密码文件（相对仓库根目录） |
|---|---|---|
| 分析数字钥匙日志、查看以往的私人 HTML 报告 | `启动 CIOS.command` → 企业域 → 日志诊断 | `.local/enterprise/config/analyst.password` |
| 核对双项目进展、查看分工和签收 | `体验双项目进展.command` → 企业域 → 协作目标 | `.local/project-review-desktop/workspace/enterprise/config/analyst.password` |

双击仓库中的 `体验双项目进展.command`，选择「企业域」。它打开日常 CIOS.app，使用单独的持久目录。用 `synthetic-reviewer` 或 `synthetic-analyst` 登录，在「协作目标」找到「请核对两个项目的进展，列出阻塞和待决策事项」，点「查看报告」。两人都能看到已分享的两项结果和发起人的签收版本。

此示例的两个随机初始密码分别保存在 `.local/project-review-desktop/workspace/enterprise/config/reviewer.password` 和同目录的 `analyst.password`。复制对应密码登录。另建企业域时，登录窗口会显示新域自己的密码目录。

## 从头完成一次核对

| 谁来操作 | 在桌面做什么 | 可以核对什么 |
|---|---|---|
| 本机操作员 | 在新工作区的登录窗口点「创建本机企业域」 | 可选企业域并登录两个账号。没有 Digital Key 安装步骤。 |
| 发起人 synthetic-reviewer | 在「Agent 插件」点「安装双项目进展核对」，确认安装并启用。从首页打开原生协作对话，输入「请核对两个项目的进展，列出阻塞和待决策事项」。 | 对话返回两项分工，两项都等待成员授权。 |
| 发起人 | 在「协作目标 → 查看报告 → 授权我的 Agent」新增资料「合成项目青禾，12月11日。QH-04 已完成接口联调，下一轮测试日期待确认。」 | 确认本次授权后复核草稿，对照原文与 QH-04，再分享。 |
| 另一位负责人 synthetic-analyst | 切换账号，在自己的分工中新增资料「合成项目山岚，12月11日。SL-09 等待测试样件，负责人需要决定是否调整排期。」授权、复核并分享。 | 个人输入及草稿属于本人；核对记录编号后才提交给团队。 |
| 发起人 | 打开同一报告，核对两个项目的摘要，点「验收这份报告 → 确认验收」。 | 记录签收人、报告版本。完全退出后重新登录，仍可打开同版回执。 |

如需在已准备的示例中再做一轮，从首页另开原生协作对话。原有签收可随时回读。

## 组件和账号权限

```flow
登录窗口 -> 域服务: 创建企业域、私人空间和两位体验成员
原生协作对话 -> 调度 Agent: 提交当前成员的一条目标
调度 Agent -> 双项目进展核对 Agent: 选择已启用的能力并派单
双项目进展核对 Agent -> 两位负责人: 分别请求本次输入的授权
两位负责人 -> 工作台报告: 各自复核后共享摘要
工作台报告 -> 发起人: 签收两项结果的共同版本
```

账号插件通过本机登录窗口调用同一初始化服务。新域在临时目录中生成账号、凭据和数据库，全部成功后才移动到目标位置。每个目标目录使用互斥锁。已有企业目录会拒绝重复初始化。只创建企业协作域时，组件登记、调用许可和 wheel 目录均为空。

通用协作首页接收自然语言目标。Agent 管理插件按空间展示清单、安装与启停；成员的输入仍须逐项授权。外部文件诊断插件按当前账号的有效许可或已有私人报告决定入口。服务端每次读写核对空间与身份。

撤销调用许可后，本人可以读原报告，再次分析会被拒绝。多人诊断取决于已登记组件、空间 Agent 启停以及另一位成员的调用许可。

## 保留已有 Digital Key 诊断

双击 `启动 CIOS.command`，选择「企业域」，用上表中的日常密码登录 `synthetic-analyst`。在首页点「进入日志诊断」，或在导航中点「日志诊断」。在「我的诊断报告」中，可将「体验-基线-连接池超时.log」与「体验-复测-仅发起连接.jsonl」对照。

基线在原始 L2、10:00:10.000 出现连接池超时并命中 DKRA-IOS-001。复测只有连接发起事件；其采集范围内没有可引用的异常。升级后还可打开新增的「P1-已有企业域-合成连接池.log」。这些文件均为合成输入。

从零体验诊断时，在 Dock 的 CIOS 菜单选「创建 Digital Key 诊断体验域…」，按提示选择经核对的 0.5.0 wheel。已配置的空间继续使用原数据库、私人报告和逐账号许可。

## 重跑完整验收

在有 Playwright Core 的本机开发环境，从仓库根目录运行以下命令。桌面离线包已经包含 Python、模型、企业域服务和双项目清单。诊断回归另外使用本机已登记的 0.5.0 wheel。

```sh
app="dist/CIOS-darwin-arm64/CIOS.app"
wheel=".local/enterprise/packages/digital_key_reliability-0.5.0-py3-none-any.whl"
node desktop/test_identity_desktop.cjs "$app" --project-review
node desktop/test_identity_desktop.cjs "$app" --file-diagnosis "$wheel"
node desktop/test_optional_diagnosis.cjs "$app" "$wheel"
python3 desktop/test_service.py --resources "$app/Contents/Resources" --wheel "$wheel"
```

双项目用例通过真实登录窗口创建域，并比对原有家庭数据库。它检查双向访问隔离、离线模型草稿、签收和重启版本。诊断用例通过文件入口验证原始行、离线 HTML 和账号隔离。

插件停启用例分别操作空间内的 Agent 管理和 DSH 恢复助手，恢复后读取原报告。域服务用例检查错误包回滚、并发创建、重复创建保护以及后续登记、授权和撤权。

本阶段覆盖两个项目的一轮核对。跨期进展、按项目维护来源与负责人，以及撤回后的周报重签在 [P2 产品计划](../PRODUCT_PLAN.md) 中跟踪。
