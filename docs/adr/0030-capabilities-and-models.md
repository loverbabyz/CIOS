---
title: 企业能力分发与 DSH 模型配置
subtitle: CIOS 工作台 0.5.0
template: doc
theme: blueprint
lang: zh
---

工作台复用 DSH 自带的模型设置。成员可把已配置的提供方用于协作。企业目标新增发布核对，能逐条指出哪项变更缺少测试，以及谁可以补证。

## 从一句话发起核对

在企业席位的「我的能力」中，为本空间登记自己能提供的清单。职责可选发布变更、测试结果或两者。登记职责后，每次使用清单仍需本人同意。

在工作台首页的原生协作对话或目标输入框填写“核对本次发布的变更和测试结果，告诉我哪项缺验证”。分发器根据本空间有效成员的登记职责选人。缺少提供者时，它会说明缺哪一类资料。数字钥匙连接日志目标继续交给已许可的 Digital Key 分析员。

```flow
企业目标 -> 能力目录
能力目录 -> 数字钥匙日志诊断: 匹配日志分析目标
能力目录 -> 发布变更与测试核对: 匹配发布核对目标
发布变更与测试核对 -> 清单提供者: 分别请求本次授权
清单提供者 -> 逐项核对: 核对编号、状态和行号
逐项核对 -> 测试清单提供者: 缺少记录、失败或跳过
测试清单提供者 -> 逐项核对: 补证并重新授权
逐项核对 -> 复核人签收: 每项变更均已通过
```

## 两份清单如何核对

变更清单每行一个编号，可附说明，例如 `CHG-102 收件箱筛选`。测试清单每行一个编号和状态，例如 `CHG-102 PASS`。支持 PASS、FAIL、SKIP，每份清单支持 1 至 50 个不同编号。重复编号或无法解析的行需要提供者修正。

| 随包例子 | 报告中的可见结果 |
|---|---|
| 变更包含 CHG-101、CHG-102，测试只有 CHG-101 PASS | 指出 CHG-102 在变更清单第 2 行，缺少对应测试记录。复核人暂时无法签收 |
| 测试提供者点击「补充测试结果」，重新授权两项均通过的清单 | 报告显示 CHG-102 对应测试清单第 2 行，可以签收当前版本 |
| 成员撤回、来源删除或成员退出 | 当前核对结果和依赖它的签收回执失效。后续读取按最新授权计算 |

核对在域服务内按编号执行。私有说明和原文保存在所属域。参与者得到已授权的编号、状态和行号，合成样例有标识。此结果只证明两份清单中存在对应的通过记录。判断测试设计是否充分仍由复核人负责。

## 选择协作模型

1. 打开桌面左下角账号菜单，选择「设置 → 模型」。
2. 若已有提供方，直接进入下一步。新增时选择「添加模型提供商 → 自定义模型 API」，填入提供方地址与模型 ID。兼容服务选 OpenAI Chat Completions，按服务要求在 DSH 填写凭据。
3. 新建一条普通 DSH 会话。点击输入框下方的模型选择器，选择模型条目。DSH 自动将这次选择保存为 Profile 默认模型。
4. 回到「CIOS 工作台 → 我的能力 → 协作推理模型」。核对名称后，点击「使用 DSH 默认模型」，确认用于自己发起的协作。

模型选择只属于当前域的这个成员。以后改选 DSH 默认模型，重复第 4 步即可用新模型发起协作。保持离线模式时，随包 Qwen 直接在本机运行。

| 环节 | 执行位置与授权 |
|---|---|
| 理解目标、拆分和模型复核 | 可使用明确选定的 DSH 模型。成员授权使用私人输入时，会看到目标模型并单独确认发送 |
| 模型凭据和连接 | 由 DSH 持有。域进程经父子管道提交本轮获准文本，Host 调用已登记的提供方 |
| 在途任务 | 记录提供方、模型和路由指纹。改选默认后，旧任务仍使用原有有效路由。原路由失效则停止发送 |
| Digital Key 原始日志、发布清单、进度和回执 | 由本机工具或域服务处理。查询当前状态不调用推理模型 |

CIOS 随桌面使用 Harness 0.2.2-rc.5。模型设置页面来自 `@deepseek-ai/dsh-client-ui-settings-models`，默认选择来自 `@deepseek-ai/dsh-agent-default-model`。自定义兼容 API 可使用 `@deepseek-ai/dsh-llm-pi-ai`。原生会话通过「CIOS 协作」把目标发给工作台。成员选定的模型执行推理。[模型设置源码](https://github.com/deepseek-ai/deepseek-harness/tree/9c2670d3bce5275e0d1610272958121af87787bb/packages/client/ui-settings-models) · [默认模型服务](https://github.com/deepseek-ai/deepseek-harness/tree/9c2670d3bce5275e0d1610272958121af87787bb/packages/core/agent-default-model) · [模型提供方适配器](https://github.com/deepseek-ai/deepseek-harness/tree/9c2670d3bce5275e0d1610272958121af87787bb/packages/llm/llm-pi-ai)

## 实现与复验

`cios/capability_router.py` 为两个企业能力登记目标匹配、分发和回执。每项能力自行检查成员职责或调用许可。开放式文字协作仍走模型拆分。接入新的受支持业务时在目录登记处理器，聊天入口复用同一套分发代码。

`cios/release_checks.py` 逐行解析已授权清单；`cios/missions.py` 按当前成员和有效授权组装报告、待办、签收版本。`desktop/dsh-plugin/model-bridge.cjs` 复用上游 Host 模型接口；`cios/host_model.py` 限定管道协议与模型返回格式。模型设置、身份与清单分工分别持久化。

从空 Profile 运行以下桌面验收。需要已安装的 Playwright、签名 App 和原版 Digital Key wheel。最后一条命令指定两个不同的本机 GGUF 文件，可在仅监听回环的测试提供方上复验真正推理。省略两个模型路径时只验证协议。

```sh
node desktop/acceptance.cjs /path/to/CIOS.app /path/to/digital_key_reliability-0.5.0.whl --check-lan --compare-manual
node --test desktop/test_model_bridge.cjs desktop/test_chat.cjs
node desktop/test_provider_desktop.cjs /path/to/CIOS.app /path/to/first.gguf /path/to/second.gguf
```
