# Collaborative Intelligence OS

工作台的「场景调度 Agent」可按空间独立启停。用一句“核对本轮发布变更和测试结果，同时从手机钥匙连接日志中找出超时线索”启动两个分工。成员各自授权，在总报告核对证据后一次签收。[操作与设计](docs/adr/0032-scheduler-plugin.html)

CIOS 桌面基座 0.3.0 在「设置 → 模型」管理提供方和默认模型。也可在 Dock 中右键点 CIOS 图标，选择「CIOS → 模型配置…」直达。要在本机推理，选择「CIOS 离线」及具体模型，点击「保存基座默认模型」。同一菜单的「导入离线模型…」可添加 GGUF。[使用步骤与复验命令](docs/adr/0030-capabilities-and-models.md) · [离线图解](docs/adr/0030-capabilities-and-models.html)

## macOS 桌面版

Apple Silicon 的桌面离线包为 `CIOS-desktop-0.5.0-macOS-arm64.zip`。解压后可将 `CIOS.app` 拖到「应用程序」并打开，Python 与本机推理模型随 App 提供。完整离线模型需要 macOS 26 或更高版本。

从源码完成桌面构建后，可在仓库根目录用 `ditto -c -k --keepParent dist/CIOS-darwin-arm64/CIOS.app dist/CIOS-desktop-0.5.0-macOS-arm64.zip` 生成同格式的安装包。

双击 `CIOS.app`，从 DSH 侧栏进入「CIOS 工作台」，选域并登录自己的账号。打开「身份与权限」可查看本人在各空间的角色和工具调用许可。切换身份需要重新认证。首次使用会创建家庭体验空间，Dock 菜单可连接已有 CIOS 目录。

空间创建者可在「空间与成员」将已加入的成员设为 Agent 管理员，或撤销该角色。管理员可管理本空间的 Agent 目录，每次工具调用、资料共享和报告签收仍遵循各自的授权。家庭和企业账号分别认证。[账号、角色与插件设计](docs/adr/0033-app-feature-plugins.html)

桌面、模型、多用户账户、协作目标、议案、成员、组件、家庭手记、诊断经验及 Agent 管理均由内置 DSH 插件提供。通过「DSH NEXT → 恢复助手… → 插件管理」可分别启停，保存后重启应用。模型可以在「设置 → 模型」中配置。远程控制由独立插件提供，可从「远程控制」选择同一 Wi-Fi，开启后扫码并在 Mac 上确认。

在「Agent 插件」查看本空间的目录。空间创建者可安装清单、启用或停用版本。安装交接核验示例后，从原生对话输入“请核对交接清单”，调度器按插件声明建立成员分工。Digital Key 诊断、发布核对和自定义 Agent 共用空间调度入口。[Agent 插件清单示例](components/agents/handoff-review/manifest.json) · [调度与安装图解](docs/adr/0031-agent-scheduler.html)

在「工作台首页」选定空间，点击「打开原生协作对话」，直接输入目标。例如「请从手机钥匙连接日志里找出超时线索，交给我复核」。基座选择的离线模型可直接用于新的桌面协作。使用外部模型时，发起人在首页点「协作模型授权」并确认提供方。输入框旁的「CIOS 工作台」可返回成员待办。成员可在授权窗口点「新增本次资料」，保存后核对原文，再确认授权、复核结果。发起人签收当前版本。分发后可在原对话问“签收了吗”。已有目标从「协作目标 → 查看报告 → 在对话中查看进度」进入，回复显示当前阶段、本人待办和有效回执。[对话与授权设计](docs/adr/0029-native-conversation.md) · [离线图解](docs/adr/0029-native-conversation.html)

CIOS 运行完整 DSH Desktop NEXT 主进程、Cordis Host 和客户端，用独立插件注册域服务、侧栏导航与主面板。成员直接在 DSH 主窗口中授权、执行和签收。应用业务模块位于 `cios_app/`，与对应桌面插件在 `desktop/distribution.json` 中关联。Django 仅装入这些模块声明的 JSON 服务。独立运行 `manage.py runserver` 提供 API；原有双击启动器会额外启动兼容浏览器客户端。完整构建内含本机 Python 和离线 Qwen。企业诊断使用部署方持有的 Digital Key 0.5.0 wheel。[桌面构建与体验](docs/adr/0028-desktop-workbench.md) · [离线图解](docs/adr/0028-desktop-workbench.html)

## 企业工作台的 Digital Key BLE 诊断

在企业空间点「查询诊断经验」，可用自然语言查已签收复测的候选规则、事件与会话数、已验收行动。每条回答都可打开对应版本的依据，再查看行动前报告与复测报告。运行 `./体验自然语言诊断.command --cases` 可从一个已签收案例开始。[操作图解](docs/WORKBENCH_ACCEPTANCE.html)

行动任务验收后，复核人可从原报告点「发起行动后复测」。同一分析员重新选择日志并授权，复核人签收本轮报告后，两人即可对照两次统计与候选规则。运行 `./体验自然语言诊断.command --retest` 可以直接从已验收的合成任务开始。[操作图解](docs/WORKBENCH_ACCEPTANCE.html)

签收诊断后，复核人可在同一份报告中点「拟定诊断后续行动」。双方分别会签后，可指定分析员认领并提交落实结果，由复核人验收。运行 `./体验自然语言诊断.command --follow-up` 可从已签收的合成诊断开始。[工作台操作图解](docs/WORKBENCH_ACCEPTANCE.html)

证据不足时，复核人可在签收前点「退回补充日志」并说明缺项。分析员收到补证待办，重新选择输入并授权后，复核人核对新版诊断。运行 `./体验自然语言诊断.command --recheck` 可从只有一条连接开始事件的合成报告体验整个过程。[双人操作图解](docs/WORKBENCH_ACCEPTANCE.html)

在企业协作空间点「用自然语言发起诊断」，写下要核对的问题并选一位日志分析员。复核人确认本机 Qwen 选出的组件，分析员选择一份私人输入或随包合成样例并授权。Digital Key 0.5.0 执行后将候选规则、等级和计数直接交给复核人。双击「体验自然语言诊断.command」可以从空白目标开始；自动复验使用 `./体验自然语言诊断.command --verify`。[双人操作图解](docs/WORKBENCH_ACCEPTANCE.html)

已获 0.5.0 调用许可的分析员可从「我的能力」或自己执行中的议案任务运行合成日志，私下查看候选规则、证据等级及对应原文。选「用这份证据提交任务」后可预览和编辑说明，确认后发起人可核对计数并验收。双击「体验企业诊断协作.command」可从已会签的双人任务开始。已有企业实例自动使用已安装的 wheel，其他目录可用 `--wheel` 提供 Digital Key 独立发行件。[工作台步骤](docs/WORKBENCH_ACCEPTANCE.html)

## 本机大模型与双人协作

双击「体验议案漏项补正.command」，以 demo-alice 打开已会签的四人议案。点「让 Agent 拆分」并选三项，工作台显示「缺项 · 退库登记条数」。发起人可以补写第四项，也可以重新拆成四项。逐项核对通过后才能发布。运行 `./体验议案漏项补正.command --verify` 可复验人工补正、四人提交与汇总回执。[操作图解](docs/MODEL_ACCEPTANCE.html)

家庭和企业工作台中，打开已通过且尚未转成任务的议案，发起人可点「让 Agent 拆分」。成员分别认领并并行提交，全部提交后发起人汇总验收。直接体验请双击「体验并行子任务.command」，使用终端提供的三个合成账号。重跑完整案例可执行 `./体验并行子任务.command --verify`。[工作台图解](docs/MODEL_ACCEPTANCE.html)

双击「体验议案任务.command」可从一份三人已通过的合成议案开始。Alice 转为任务，Bob 或 Chen 认领后运行组件并提交结果，Alice 验收。家庭和企业工作台中的有效会签议案均有同一入口。自动验收运行 `./体验议案任务.command --verify`。[体验步骤](docs/MODEL_ACCEPTANCE.html)

三人共同决策可直接双击「体验三人会签.command」。三名合成成员已经分别用本机模型核对库存、需求和到货清单，登录后可以对补货议案同意或要求修改。日常工作台在「核对分工草案」提供「全员会签行动议案」。自动验收使用 `./体验三人会签.command --verify`；独立设备入口沿用 `--ios-simulator UDID` 或 `--ssh-peer HOST`。[操作图解](docs/MODEL_ACCEPTANCE.html)

双击「体验验收补正.command」可直接进入一份待补正的合成报告。Bob 从自己的收件箱核对原文、补上号码布数量并重新分享，Alice 签收新版。运行 `./体验验收补正.command --verify` 可自动验收同一流程。操作步骤见[模型协作图解](docs/MODEL_ACCEPTANCE.html)。

家庭及企业工作台均可选择「用大模型拆解目标」。发起人确认分工后，每位成员授权一份自己的文本。最后一人确认后，离线任务由本机服务在后台执行，关闭网页或登出后仍可继续。若服务中断，重启同一实例即可恢复。成员也可授权复核 Agent 对照草稿与原文，查看建议和逐字引述。只有本人能预览和发布结果，发起人验收当前报告。随包离线模型为 Qwen2.5-1.5B-Instruct Q4_K_M。桌面可在基座「设置 → 模型」改选模型，使用外部提供方的任务执行期间需保持桌面应用运行。

在模型版发行包完成基础安装后运行 `.venv/bin/python scripts/install_model.py`。双击「体验模型协作.command」即可用预置合成材料从头操作。命令加 `--verify` 验证真实模型，用 `--ios-simulator UDID` 或 `--ssh-peer HOST` 让第二端参与同一流程。完整验收命令加 `--with-model` 会运行真实模型、浏览器流程和临时企业服务的中断恢复用例。恢复用例使用实际 150 秒领取期限。安装平台、材料和验收证据见[中文体验说明](docs/MODEL_ACCEPTANCE.md)和[离线图解](docs/MODEL_ACCEPTANCE.html)。


CIOS 本地版提供私人空间、定向只读共享、受限组件执行、个人资料库及家庭与团队任务。你也可以为自己的待办设定有次数上限的站内提醒，确认后生效，随时可暂停或撤回。所有演示请使用合成数据。

首次离线安装请看 [开始使用](开始使用.md)。本机版各阶段的验收方式、实测结果和适用边界见 [整体验收记录](docs/LOCAL_ACCEPTANCE.md)。

## 从目标到验收

在企业工作台的「协作目标」中选择「三个 Agent 协作诊断」。只需描述诊断目标，分发 Agent 会选择有许可的成员和工具。分析员同意后，分析与独立证据验证自动执行，发起人核对当前报告后签收。[模块设计索引](docs/ARCHITECTURE.md) · [流程和验收图解](docs/adr/0027-three-diagnostic-agents.html)

个人域与企业域都提供 `/workbench/`。打开「空间与成员」创建或加入空间，随后在「协作目标」点名参与者。每人可以在「我的能力」运行自己获准使用的组件，预览允许他人看到的指标，再向目标提交结论。「需要我处理」显示待提交项、成员遇到的阻碍和待验收报告。发起人只可验收当前全员完成的版本。

希望马上走完流程时，双击「体验协作工作台.command」。终端会显示三位临时合成用户的登录信息及目标地址。演示库独立，退出时清理。操作和证据字段见[协作工作台图解](docs/WORKBENCH_ACCEPTANCE.html)，客户端契约见[ADR 0014](docs/adr/0014-workspace-missions.md)。

在已安装 Chrome 和 playwright-core 的验证机，使用 `.venv/bin/python scripts/verify_local.py --wheel /path/to/0.5.0.whl --previous-wheel /path/to/0.2.0.whl` 完整复验。命令从本包的虚拟环境启动各组用例，使用临时数据库，在失败处返回非零状态。若 playwright-core 不在 Node 的默认检索路径，可用 NODE_PATH 指向其所在的 node_modules 目录。

## 本机家庭网页版

安装依赖后双击「启动家庭网页版.command」。新实例会提示为 `synthetic-alice` 和 `synthetic-bob` 分别设置密码。两个账户开通后，保持终端打开，在这台 Mac 的 Safari 或 Chrome 中打开终端显示的本机地址。下次双击时会复用数据库和签名密钥，端口可能变化。两人同时试用时，各用一个独立浏览器个人资料或不同浏览器。普通窗口中的多个标签页共用登录身份。

默认个人实例位于本目录的 `.local`。沿用其他个人实例时，在终端将 `CIOS_STATE_DIR` 指向其状态目录。若原签名密钥由环境提供，请同时设置原来的 `CIOS_SECRET_KEY`。已有库缺少原密钥时，启动器会提示恢复配置。需要固定端口可运行 `./启动家庭网页版.command --port 8000`。

登录时请在浏览器中直接打开启动终端显示的完整地址。旧版若反复提示「操作未获允许」，请使用修复版网页。新版在每次登录时刷新 CSRF 令牌，并为发往本机的 POST 保留同源标识。若提示「登录安全校验未通过」，请确认该地址可以保存 Cookie。若提示「用户名或密码不正确」，请核对当前实例的账号和密码。[登录 403 修复记录](docs/WEB_LOGIN_403.md)

1. 在「私人笔记」点「写笔记」，第一行可作为标题。保存后点开卡片可读全文。
2. 家庭创建者在「成员与邀请」创建家庭。另一人在自己的同一页面复制邀请地址，创建者据此发出邀请。接收人再点一次「成员与邀请」，在「待接受的邀请」中点「接受邀请」。已有家庭成员可直接进入下一步。
3. 打开自己的笔记并点「分享这条笔记」，选择家庭和接收人，确认只读分享。对方在「家庭共享」点「阅读」。
4. 分享者在「家庭共享」里的「我分享的」点「撤销分享」并确认。接收人再点「阅读」或「刷新共享」即可看到撤销结果。接收人退出后重新登录，仍能打开自己的笔记、看到已加入的家庭，已撤销的笔记不会重新出现在「收到的分享」。对方此前自行保存的副本需单独处理。

### 个人资料库、待办与站内提醒

打开自己的笔记或一条收到的只读分享，点「存为知识」或「存为记忆」。在「个人资料库」可搜索原文、阅读或移除引用。记忆最多保留 30 天。分享一旦失效，相关条目也会失效。移除引用会保留原笔记；所有者在笔记详情点「删除原笔记」并确认后，相关分享、资料引用和派生产物一并失效。

在「个人待办」新建一项待办，点「设置提醒」，填写本机时间、间隔和次数，保存草案。核对收件箱、时间和预算后点「确认启用」。家庭启动器每五秒检查一次到期计划，点「刷新收件箱」可读到已投递的提醒。首次时间取当前分钟、最多投递一次，即可当场体验。关闭启动器期间暂停投递，重新启动后按剩余额度、有效期和待办状态继续检查。

### 家庭任务

在「家庭任务」里，家庭创建者可以新建一项任务，点「分配」选择已加入的成员。承办人打开同一页，可接手、交回或在接手后标记完成。创建者可以收回未完成的分配，也可以归档已完成的任务。归档记录可在创建者页面底部展开。其他成员只能看到分配给自己的未归档任务。若对方刚做了操作，点「刷新任务」获取最新状态。

可把本机地址末尾改为 `/#tasks` 直接打开任务页；如果还没登录，登录后会回到该页。任务角色、可见范围和状态转换沿用 [ADR 0007](docs/adr/0007-group-tasks.md)。

静态资源随工程提供。网页登录使用现有 Django 数据库会话及 CSRF 保护，个人域配置沿用已有账户、数据库和密钥。浏览器用例位于 `tests/browser_family.cjs`，在装有 Node、可供 `require` 加载的 `playwright-core` 和 Chrome 的开发机运行 `node tests/browser_family.cjs`。可用 `CIOS_TEST_PYTHON` 和 `CIOS_TEST_BROWSER` 选择解释器与浏览器。测试自动使用临时数据库。网页日常运行仅需项目原有的 Python 依赖。

## 本机启动

在 CIOS 根目录执行。已验证的环境为 macOS、Python 3.12 和 Django 5.2。下列安装命令使用 Python 包索引；Apple Silicon 离线交付包中另附 wheels 和《开始使用》。

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
export CIOS_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
python manage.py migrate
python manage.py provision synthetic-alice
python manage.py provision synthetic-bob
python manage.py runserver 127.0.0.1:8000 --noreload
```

开户命令交互输入两次密码，每个账户只需创建一次。已有虚拟环境可直接激活。默认数据库在权限受限的 `.local/cios.sqlite3`。CIOS_STATE_DIR 可指定已有父目录下的独立状态目录。CIOS_SECRET_KEY 由启动环境提供；复用同一密钥可在重启后保留会话，改用新密钥会使旧会话失效。密钥、数据库和工作凭证不应进入版本控制。

在另一个终端切换到同一目录，然后分别运行以下命令。示例每次登录、创建一条合成笔记、回读结果并退出。停止服务使用 Ctrl-C。

```sh
.venv/bin/python examples/private_note.py synthetic-alice
.venv/bin/python examples/private_note.py synthetic-bob
```

## API

| 方法与路径 | 请求与结果 |
|---|---|
| GET /api/session | 获取 CSRF Cookie 和 csrfToken。 |
| POST /api/login | JSON 包含 username、password。保留会话 Cookie，使用响应中轮换后的 csrfToken。 |
| GET /api/me | 返回本人私人空间的 space UUID。 |
| GET /api/spaces/{space}/resources | 返回该私人空间的资源 ID 列表 ids。 |
| POST /api/spaces/{space}/resources | JSON 仅包含 text（1–2000 个字符）。201 返回新资源 id。 |
| GET /api/spaces/{space}/resources/{id} | 返回 id、text。 |
| POST /api/logout | 终止当前会话。 |

POST 请求须带 CSRF Cookie 及 X-CSRFToken 头。带有效 CSRF 的匿名业务请求返回 401，CSRF 失败返回 403。对他人及不存在的空间或资源返回相同的 404 正文。各响应的 X-Audit-ID 用于关联数据库事件。协议、威胁与存储边界见 [架构](docs/ARCHITECTURE.md)和[安全模型](docs/SECURITY.md)。

## 两个人共享一条笔记

在另一个终端进入项目目录，按顺序执行。下表中的大写代号须替换为前一步返回的 UUID。每次调用提示输入当前账户密码。两人可分别在自己的终端操作。

| 谁 | 命令 | 结果 |
|---|---|---|
| Bob | `.venv/bin/python examples/sharing.py synthetic-bob address` | 将 space 作为 ADDRESS 告诉 Alice。 |
| Alice | `.venv/bin/python examples/private_note.py synthetic-alice` | 保存笔记 id 为 RESOURCE。 |
| Alice | `.venv/bin/python examples/sharing.py synthetic-alice group-create 家庭清单` | 保存共享空间 id 为 GROUP。 |
| Alice | `.venv/bin/python examples/sharing.py synthetic-alice invite GROUP ADDRESS` | 向 Bob 发出邀请。 |
| Bob | `.venv/bin/python examples/sharing.py synthetic-bob invitations` | 核对空间及邀请人，保存 membership 为 MEMBER。 |
| Bob | `.venv/bin/python examples/sharing.py synthetic-bob accept GROUP MEMBER` | 接受邀请，成为成员。 |
| Alice | `.venv/bin/python examples/sharing.py synthetic-alice share GROUP RESOURCE MEMBER` | 保存授权 id 为 GRANT。 |
| Bob | `.venv/bin/python examples/sharing.py synthetic-bob read GROUP GRANT` | 回读获准的笔记。 |
| Alice | `.venv/bin/python examples/sharing.py synthetic-alice revoke GROUP GRANT` | 撤销后 Bob 重读会收到 HTTP 404，grants 列表同步移除条目。 |

双方均可向指定成员分享自己的资源。单条授权自创建起 30 天到期；退出或被移除时，该成员传入和传出的授权均失效。已交付的副本由接收方持有。

### 共享 API

以下路径位于 `/api` 下。POST 沿用会话和 CSRF 规则。执行 `.venv/bin/python examples/sharing.py --help` 可列出全部命令。

| 路径 | 操作 |
|---|---|
| /groups | GET 列出自己已加入的空间；POST 传 name 创建空间。 |
| /invitations | GET 列出本人待接受的邀请。 |
| /groups/{group}/members | GET 查看成员；POST 传 address 由创建者发出邀请。 |
| /groups/{group}/members/{member}/accept | POST 由本人接受。 |
| /groups/{group}/members/{member}/remove | POST 由本人退出、拒绝邀请或由创建者移除成员。 |
| /groups/{group}/grants | GET 列出与本人相关的有效授权；POST 传 resource、recipient 创建只读授权。 |
| /groups/{group}/grants/{grant} | GET 读取该授权的资源。 |
| /groups/{group}/grants/{grant}/revoke | POST 由授权人撤销。 |

从 M1 升级时，先停止服务并备份原状态目录，沿用原有状态路径及密钥，执行 `python manage.py migrate` 后重新启动。原私人资源保留原有 ID。首次安装依赖后可直接运行 `python tests/smoke.py`，使用临时账户体验及验证完整流程。

## 运行第一个组件

M3 提供一个按换行符统计行数的合成组件。旧版升级请先停止服务、备份原状态目录，沿用原有密钥和数据库位置，在已激活的虚拟环境运行 `python -m pip install -r requirements.txt` 和 `python manage.py migrate`。新安装可直接使用「本机启动」。

本机操作员在项目根目录注册版本，并将调用权授予已开户的 synthetic-alice。

```sh
COMPONENT_ID="$(python manage.py component register components/line-count/manifest.json components/line-count/module.wat)"
python manage.py component allow "$COMPONENT_ID" synthetic-alice
```

服务启动后，使用 `examples/private_note.py synthetic-alice` 的前述命令创建一条合成笔记，把返回的笔记 id 填入下方 RESOURCE_UUID。将 COMPONENT_UUID 替换为登记返回的组件 id。客户端提示输入自己的密码。

```sh
.venv/bin/python examples/run_component.py synthetic-alice COMPONENT_UUID RESOURCE_UUID
```

单行笔记应返回 succeeded、一个私人产物 UUID 及 `"output": {"value": 1}`。提供同一个 `--request-id UUID` 可安全重试。运行记录保留来源、空间、授权和产物的关联。操作员可执行 `python manage.py component revoke "$COMPONENT_ID" synthetic-alice` 撤销后续调用；已交付的私人产物仍归其所有。

| API | 行为 |
|---|---|
| GET /api/components | 列出自己获准使用的组件版本、清单及模块 SHA-256。 |
| POST /api/spaces/{space}/components/{component}/runs | JSON 传 resource 和 requestId。每次新执行返回 201；以 status 判断 succeeded、failed 或 cancelled。相同请求重放返回 200，参数冲突返回 409，并发名额已满返回 429。 |
| GET /api/spaces/{space}/runs/{run} | 仅本人可读取运行记录。成功产物沿用私人资源 API 读取。 |

本地 Wasm 适配器接收一份私人文本，返回一个有符号整数。企业域另提供以下 DKRA 适配器。详细清单、预算和失败码见 [组件协议](docs/COMPONENT_SPEC.md)。

## 在企业域运行 Digital Key

**首次建立可重复使用的本机体验实例。** 安装 Python 依赖后，从 CIOS 根目录执行下列命令，将最后一个参数换成独立项目提供的 0.5.0 wheel 路径。

```sh
.venv/bin/python examples/enterprise_instance.py init \
  --wheel ../digital-key-reliability/dist/offline-0.5.0/digital_key_reliability-0.5.0-py3-none-any.whl
```

初始化会核对发行包，生成本机独立凭证，建立 `synthetic-analyst` 普通账户，并仅授予 0.5.0 调用权。完成后双击「体验 Digital Key.command」运行合成样例，或双击「启动企业域.command」使用固定端口 8001。重复体验沿用数据库；再次初始化已有企业目录会退出。默认状态位于 `.local/enterprise`，也可在运行这些命令前用 `CIOS_STATE_DIR` 指定个人与企业数据库共同的父目录。持久状态、凭证及运行回执均保存在部署端。

在已有 CIOS 工程根目录快速验收。以下 wheel 来自独立项目的现有发布目录。其他安装位置请替换为对应绝对路径。测试使用临时账户和合成日志，可直接运行，无需预先配置密钥。

```sh
.venv/bin/python tests/smoke_dkra.py \
  --wheel ../digital-key-reliability/dist/offline-0.5.0/digital_key_reliability-0.5.0-py3-none-any.whl
```

交互体验时，在独立终端启动企业域。以下命令假定当前项目依赖已安装。仅首次开户；持续使用同一企业实例时从私有配置提供同一企业密钥。

```sh
source .venv/bin/activate
export CIOS_TRUST_DOMAIN=enterprise
export CIOS_ENTERPRISE_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
export CIOS_DKRA_WHEEL="$PWD/../digital-key-reliability/dist/offline-0.5.0/digital_key_reliability-0.5.0-py3-none-any.whl"
python manage.py migrate
python manage.py provision synthetic-analyst
DKRA_ID="$(python manage.py component register components/digital-key/0.5.0/manifest.json "$CIOS_DKRA_WHEEL")"
python manage.py component allow "$DKRA_ID" synthetic-analyst
python manage.py runserver 127.0.0.1:8001 --noreload
```

在第二个终端进入同一 CIOS 目录，运行 `.venv/bin/python examples/dkra_demo.py synthetic-analyst --version 0.5.0`。默认输入为随包提供的两行合成事件。输出含版本、包摘要、运行编号、产物编号和诊断摘要。预期为 2 个事件、1 个会话、证据行 L1/L2，候选规则 DKRA-IOS-001 的证据等级为 L1。通过 `--input 路径` 可指定自己的合成样例，使用 UTF-8、`dkra-event/1` JSONL，每份最多 2,000 个字符。省略版本时选择当前账户获准调用的最高版本。每次演示创建一份新的输入。

已有 0.2.0 实例可继续使用原清单 `components/digital-key/manifest.json` 和单文件配置。若需同时提供两个版本，将 `CIOS_DKRA_WHEEL` 设为含两个原名 wheel 文件的目录后重启企业域服务。登记命令的最后一个参数始终指向所登记版本的具体文件。单独登记 0.5.0 并为目标账户授权，原 0.2.0 许可仅适用于原版本。双版本验收可在上述冒烟命令末尾加 `--previous-wheel ../digital-key-reliability/dist/offline-0.2.0/digital_key_reliability-0.2.0-py3-none-any.whl`。详见 [对接验收记录](docs/adr/0012-dkra-050.md)。

企业域数据库默认位于 `.local/enterprise/cios.sqlite3`。相同用户名在两域须分别开户和授权。撤销可运行 `python manage.py component revoke "$DKRA_ID" synthetic-analyst`。宿主只读使用该 wheel，通过 SHA-256 核查整包身份；DKRA 工程的私有目录和报告不需要提供给 CIOS。当前验证限于 Apple Silicon Mac 和结构化 dkra-event/1 JSONL。

## 使用个人任务、知识与记忆

从 M4 升级时，停止服务并备份使用中的状态目录。沿用原数据库和密钥，在项目根目录执行 `.venv/bin/python manage.py migrate` 后启动服务。个人域与企业域各自升级各自的数据库。已有笔记继续可用，资料库由账户本人主动添加内容。

在另一个终端执行下列命令。将 RESOURCE_UUID 替换为自己的一条笔记编号。创建任务和搜索时，按提示输入标题或关键词。用中文关键词即可匹配中文原文。

```sh
.venv/bin/python examples/personal.py synthetic-alice task-add
.venv/bin/python examples/personal.py synthetic-alice tasks
.venv/bin/python examples/personal.py synthetic-alice save knowledge resource RESOURCE_UUID
.venv/bin/python examples/personal.py synthetic-alice search
```

接收人用 `save memory grant GRANT_UUID` 保存别人分享的笔记。用 `entries` 查看条目，`read ENTRY_UUID` 打开原文，`forget ENTRY_UUID` 忘记自己的引用。撤销后旧条目随即从列表与检索中消失。记忆最多可读取 30 天，有效共享期限更短时提前失效。用 `task-complete TASK_UUID` 标记完成，`task-forget TASK_UUID` 移除任务。

以下 API 均以 `/api/spaces/{space}` 开头，POST 沿用现有会话和 CSRF 规则。所有者删除来源会清空笔记正文及其组件后代产物，同时撤销共享和移除相关知识、记忆。忘记个人条目可保留来源。

| 路径 | 操作 |
|---|---|
| /tasks | GET 列出私人待办；POST 传 title 创建任务（最多 200 字）。 |
| /tasks/{id}/complete、/tasks/{id}/forget | POST 传空 JSON 对象，完成或移除本人任务。 |
| /library | GET 列出当前可读条目；POST 传 kind（knowledge 或 memory）、via（resource 或 grant）、source（对应 UUID）。重复保存返回原条目。 |
| /library/search | POST 传 query（1–128 字）。按区分大小写的字面子串匹配，最多返回 50 条，每条摘录最多 160 字。 |
| /library/{id}、/library/{id}/forget | GET 实时核验后取原文；在 forget 路径 POST 空 JSON 对象，移除本人引用。 |
| /resources/{id}/delete | 所有者 POST 空 JSON 对象，删除来源及其同空间后代产物。既有运行记录保留编号与状态。 |

到期或撤销在下一次读取时生效。要物理移除失效的引用行，操作员可在相应实例运行 `.venv/bin/python manage.py prune_library`，命令输出删除的引用数。备份与客户端副本有独立的保留周期。独立验证双用户、重启和撤销可直接执行 `.venv/bin/python tests/smoke_personal.py`。

## 两个成员交接一项群组任务

从 M5 升级时，先停服并备份已有状态，在原实例的密钥、信任域和状态目录配置下运行 `.venv/bin/python manage.py migrate` 后启动服务。新表初始为空。要直接体验三人交接，可在项目根目录运行 `.venv/bin/python tests/smoke_groups.py`，它会自动开户并使用临时数据库。

手工体验时，先按「两个人共享一条笔记」中的邀请步骤建组并接受邀请。以下命令中的 GROUP 和 MEMBER 分别是组 UUID 和接收方本次加入的成员 UUID。TASK 是新建任务返回的 id。每次状态变更请使用上次回包中的 revision 替换 REV。负责人新建时输入任务标题，仅负责人和当前承办成员可见。

| 谁 | 在项目根目录执行 | 预期结果 |
|---|---|---|
| Alice（负责人） | `.venv/bin/python examples/sharing.py synthetic-alice task-new GROUP` | 创建归组的待分配任务，返回 TASK 与 revision。 |
| Alice | `.venv/bin/python examples/sharing.py synthetic-alice task-assign GROUP TASK REV MEMBER` | 任务进入 offered，Bob 可以看到。 |
| Bob | `.venv/bin/python examples/sharing.py synthetic-bob task-list GROUP` | 查看分配给自己的任务及当前版本。 |
| Bob | `.venv/bin/python examples/sharing.py synthetic-bob task-accept GROUP TASK REV` | 本人明确接受，进入 accepted。 |
| Bob | `.venv/bin/python examples/sharing.py synthetic-bob task-complete GROUP TASK REV` | 进入 done，保留本次承办记录。 |

要交回未完成任务，负责人或当前承办成员使用 `task-return GROUP TASK REV`。当承办者自行退出或被负责人移除时，未完成任务自动回到 open，负责人可用 `task-read GROUP TASK` 读取新版本后重新分配。已完成的任务继续归组，原成员重新加入后只看到新分配给自己的任务。

已完成事项也可以单独收回查看权。负责人执行 `task-archive GROUP TASK REV` 后，群组保留最终承办记录。原承办人的其他任务和成员资格继续有效。

API 基础路径为 `/api/groups/{group}/tasks`。GET 列出可见任务；POST 传 title（1–200 字符）和 requestId（UUID）新建。相同标题和请求编号可重试创建，CLI 支持 `task-new GROUP --request-id UUID`。GET `/{task}` 查看一项任务。POST `/{task}/assign` 传 member 和 revision；`/{task}/accept`、`/{task}/return`、`/{task}/complete`、`/{task}/archive` 只传 revision。版本按回包中的 JSON 字符串原样提交。旧版本或无效的状态转换返回 409，此时重新读取后再决定。所有操作沿用会话、CSRF 与审计规则。角色和可见范围见 [ADR 0007](docs/adr/0007-group-tasks.md)。

## 升级与回退组件版本

从 M6 升级时，先停止服务并备份实例状态。沿用该实例的密钥、信任域和状态目录，执行 `.venv/bin/python manage.py migrate`。旧版本、逐人许可、运行记录和产物沿用原编号。要用临时账户直接验证全流程，在已安装依赖的项目根目录运行 `.venv/bin/python tests/smoke_releases.py`。

以下在已激活虚拟环境的个人域执行，账户和私有输入沿用「运行第一个组件」。假设 synthetic-lines 尚未发布；已有发布时先查 history 并核对当前修订号。register 可重复登记完全相同的清单与模块。普通用户调用版本的许可由操作员单独授予。

```sh
OLD="$(python manage.py component register components/line-count/manifest.json components/line-count/module.wat)"
NEW="$(python manage.py component register components/line-count/1.1.0/manifest.json components/line-count/1.1.0/module.wat)"
python manage.py release history synthetic-lines
python manage.py component allow "$OLD" synthetic-alice
python manage.py release publish "$OLD" --expect 0
```

保持服务运行，在另一个终端将 RESOURCE_UUID 替换为 Alice 自己的资源编号。未加 `--release` 的原命令按固定版本 UUID 调用。

```sh
.venv/bin/python examples/run_component.py synthetic-alice synthetic-lines RESOURCE_UUID --release
```

要把新版分发给 Alice，接着在操作员终端执行以下两条命令，然后用新请求编号再次运行客户端。1.1.0 增加了对单独 CR 换行符的识别。新旧两版的输出仍是整数对象。

```sh
python manage.py component allow "$NEW" synthetic-alice
python manage.py release publish "$NEW" --expect 1
```

恢复最初发布时运行 `python manage.py release rollback synthetic-lines --to 1 --expect 2`。这会追加修订 3。通过 `release history synthetic-lines` 可查三个修订、具体版本、摘要与回退来源。发布发生冲突时先查看历史，再决定是否重试。需要停用某个旧版本时，按账户执行 `component revoke`。

| 接口 | 行为 |
|---|---|
| GET /api/releases | 仅列出当前账户可调用的当前发布。 |
| POST /api/spaces/{space}/releases/{name}/runs | 传 resource 与 requestId。新请求固定到当时的版本和许可；重试用原始绑定。未获当前版许可返回 404。 |
| GET /api/spaces/{space}/runs/{run} | 运行所有者可查看实际版本、摘要、发布编号及产物。固定 UUID 入口和历史旧运行的 release 字段为 null。 |

同一请求重试可传 `--request-id UUID`。用户保有原始版本许可时，即使当前发布已切换，仍可拿回原产物。原许可已经撤销时重试受拒，撤销后重新授予也不会恢复旧请求。相同编号改换输入或调用入口会在具备相应权限时返回 409。角色、兼容规则及信任域说明见 [ADR 0008](docs/adr/0008-local-component-releases.md)。

## 为私人待办启用提醒

从 M7 升级时，先停服并备份实例状态。沿用该实例的密钥、信任域和状态目录，执行 `.venv/bin/python manage.py migrate` 后重新启动。已有待办会继续保留，首次升级的提醒列表为空。要用两个临时账户验证完整流程，直接运行 `.venv/bin/python tests/smoke_reminders.py`。

交互体验时，先按「本机启动」启动服务并在同一空间创建一个私人待办。进入项目根目录，执行下列命令，将 TASK_UUID 换成待办编号。例子从当前时刻开始，持续一天，间隔 60 分钟，最多两次。创建会返回提醒 id，后续用它替换 REMINDER_UUID。

```sh
FIRST="$(.venv/bin/python -c 'from datetime import datetime, timezone; print(datetime.now(timezone.utc).isoformat())')"
UNTIL="$(.venv/bin/python -c 'from datetime import datetime, timedelta, timezone; print((datetime.now(timezone.utc)+timedelta(days=1)).isoformat())')"
.venv/bin/python examples/reminders.py synthetic-alice draft TASK_UUID --first-at "$FIRST" --until "$UNTIL" --interval-minutes 60 --max-runs 2
.venv/bin/python examples/reminders.py synthetic-alice confirm REMINDER_UUID
```

确认命令会显示待办、目标私人空间、起止时刻、间隔和次数。核对后输入“确认”启用。然后在已设置同一实例环境变量的终端执行调度命令。一次处理会打印本轮投递数，可供手工复验。要持续检查到期事项，将调度命令改为 `.venv/bin/python manage.py dispatch_reminders --watch`，保持该终端运行，Ctrl-C 可停止。

```sh
.venv/bin/python manage.py dispatch_reminders
.venv/bin/python examples/reminders.py synthetic-alice inbox
```

用 `list` 查看计划，`show REMINDER_UUID` 查看剩余可用次数所需的 maxRuns、used 和下次时间。`pause`、`resume`、`revoke` 均接受同一提醒编号。恢复时会再次显示范围并等待确认。撤回永久停止该计划；已收到的提醒保留在私人收件箱。忘记源待办会同时移除其提醒计划和站内记录。

以下 API 位于 `/api/spaces/{space}` 下。时间使用含 UTC 偏移的 ISO 字符串；请求中的间隔、次数及 revision 按字符串提交。

| 路径 | 操作 |
|---|---|
| POST /tasks/{task}/reminders | 传 requestId（UUID）、firstAt、expiresAt、intervalMinutes 和 maxRuns，建立不可变草案。相同请求编号与参数可安全重试。 |
| GET /reminders、/reminders/{id}、/reminders/inbox | 查看本人的计划、详情和已投递的站内提醒。 |
| POST /reminders/{id}/confirm、/pause、/resume | 传当前 revision，按状态启用、暂停或恢复。陈旧版本或不合法转换返回 409。 |
| POST /reminders/{id}/revoke | 传空 JSON 对象，终止授权，可重复提交。 |

运行时按计划检查待办归属、账户状态、起止时间和剩余次数。逾期检查最多补发一条，之后重新计时。预算耗尽、到期或源任务完成后停止新投递。当前收件箱和调度器均位于一个本机实例内。详见 [ADR 0009](docs/adr/0009-private-reminder-consent.md)。

## 复验与查看审计

在已激活虚拟环境并设置 CIOS_SECRET_KEY 的终端执行。

```sh
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test cios -v 2
python tests/smoke.py
python tests/smoke_personal.py
python tests/smoke_groups.py
python tests/smoke_releases.py
python tests/smoke_reminders.py
python tests/smoke_family_install.py
python manage.py shell -c 'from cios.models import AuditEvent; print(list(AuditEvent.objects.order_by("-occurred_at").values()[:5]))'
```

smoke 在临时目录新建数据库和两个测试用户，绑定临时回环端口，验证 HTTP 和重启后的读取，随后关闭进程并清理。测试详情见 [PROGRESS.md](PROGRESS.md)。审计读取命令须在受信本机操作员环境运行。

## 工程入口

[愿景](docs/VISION.md) · [设计原则](docs/PRINCIPLES.md) · [组件协议](docs/COMPONENT_SPEC.md) · [架构决策](docs/adr/) · [路线图](ROADMAP.md) · [挑战记录](IMPOSSIBLE.md)

## 家庭活动时段协商

个人域登录后打开「活动时段」，或访问当前本机地址的 `/#availability`。已加入同一家庭的两人即可使用。

1. 任一人在「发起活动」选择另一位参加人、活动名称和日期。
2. 两人分别点「查看活动」，展开上午或下午等时段，每格代表从标记时间开始的半小时，然后保存。日期和时间按北京时间计算。空选择表示当天没有可提供的时段。
3. 双方各自点「刷新状态」，检查自己的选择，再点「授权本次计算」。任一人都可以点击「计算共同时间」。例如一人选 14:00–16:00，另一人选 15:00–17:00，双方只会得到 15:00–16:00。
4. 点「撤回我的时段」会清除本人选择，两人之前的授权随即失效。实际改选也需要双方重新授权。页面已显示或被复制的交集可能继续留在接收方手中。

向现有本机实例升级时，先备份当前状态目录中的数据库，再在原状态目录和原签名密钥下执行 `.venv/bin/python manage.py migrate --noinput` 并重启服务。新增接口位于个人域 `/api/groups/<家庭 ID>/activities`。协商的输入、计算及留存规则见 [ADR 0011](docs/adr/0011-family-availability.md)。

### 委托个人 Agent 找一个时间

双方保存选择后，在活动详情底部点「委托对方 Agent 找时间」。另一位参加人刷新详情并点「接受并让我的 Agent 回复」。双方可以读取最早的一个共同半小时，或得到没有重合时间的答复。任一方可撤销。操作顺序、实例和结果可见范围见 [方案讲解](docs/adr/0013-personal-agent-delegation.html)。

API 使用 `POST /api/groups/<家庭 ID>/activities/<活动 ID>/first-slot/<操作>`。操作为 `offer`、`accept`、`result` 或 `revoke`，JSON 只含字符串 `revision`。活动详情的 `delegation` 返回当前消息或空值。`result` 返回委托编号及 `firstSlot`，0 到 47 对应北京时间当天的半小时索引，空值表示没有共同时间。
