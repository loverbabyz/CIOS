# 架构与领域模型

## 从项目总目标定位模块设计

| 能力 | 方案与详细设计 |
|---|---|
| M0–M2 身份、私人空间与共享 | [信任边界](SECURITY.md)、[认证与审计](adr/0001-local-security-baseline.md)、[逐资源共享与撤回](adr/0003-read-sharing.md) |
| M3–M4 组件与行业 Agent | [组件契约](COMPONENT_SPEC.md)、[Wasm 执行](adr/0004-wasm-execution.md)、[企业 Digital Key 0.5.0](adr/0012-dkra-050.md) |
| M5 个人知识 | [来源、限期记忆与删除](adr/0006-personal-library.md)、[已签收案例检索](adr/0026-diagnostic-case-queries.md) |
| M6 多成员协作 | [委托](adr/0013-personal-agent-delegation.md)、[模型与逐人授权](adr/0015-local-model-consent.md)、[会签](adr/0018-unanimous-decisions.md)、[并行分工](adr/0020-parallel-decision-tasks.md)、[漏项补正](adr/0021-proposal-coverage.md) |
| M7 版本与调用许可 | [本域分发与版本回退](adr/0008-local-component-releases.md) |
| M8 主动执行 | [授权提醒](adr/0009-private-reminder-consent.md)、[后台执行与中断恢复](adr/0016-background-execution.md) |
| 企业个人日志诊断 | [外部文件匹配 Digital Key、证据重放及私人 HTML 报告](adr/0035-file-diagnosis.md) |
| 企业多人诊断协作 | [分发、分析、独立验证与签收](adr/0027-three-diagnostic-agents.md)、[后续行动](adr/0024-diagnostic-followup.md)、[复测对照](adr/0025-diagnostic-retests.md) |
| App 业务插件与多用户 | [插件注册、账户切换和空间级角色授权](adr/0033-app-feature-plugins.md) |
| 桌面多用户身份 | [登录、账号切换、原生对话历史及插件隔离](adr/0034-desktop-identity.md) |
| macOS 桌面宿主 | [窗口会话、域进程、持久化与离线打包](adr/0028-desktop-workbench.md) |

## M1 请求路径

本机客户端 → Django JSON API → 数据库会话解析 → 所有者限定查询 → SQLite。管理命令在一个事务内创建普通账户和唯一私人空间。资源仅持有空间外键，所有者由空间推导。读取要求资源 ID、空间 ID 和会话用户同时匹配。列表和创建先用同一用户条件取得空间。审计与资源变更在同一数据库事务内提交。

| 实体 | M1 数据与约束 |
|---|---|
| User / Session | Django 普通用户、加盐密码散列、服务端会话；停用、验密及退出由框架处理。 |
| Space | UUID 主键，owner 到 User 的一对一关系。账户通过管理命令开户。 |
| Resource | UUID 主键，一个必需的 space 外键及短文本。当前分类统一为 private。 |
| AuditEvent | 时间、事件 ID、当前主体、动作、请求的空间及资源 UUID、响应状态。仅可信本机操作员查询。 |

## 共享空间与后续接口

- **空间与授权（M2 已实现）**。SharedWorkspace 统一表达家庭、团队和项目。每次加入对应一条 Membership。创建者管理成员，受邀用户自己接受。ReadGrant 将两个成员关系绑定到授权人的原私人资源。列表与读取限定共享空间、双方成员关系、资源所有者、撤销时间和有效期。每个生命周期变更和审计同事务提交。详见 [ADR 0003](adr/0003-read-sharing.md)。
- **服务身份与执行（M3 已实现）**。ComponentVersion 固定版本、清单、模块字节及摘要；InvocationPermit 将账户绑定至单个版本。Execution 保存独立运行标识、请求去重键、输入、产物和终态。网关进行两次授权检查，中间通过独立 Wasmtime 子进程执行。读取和提交产物遵循私人空间边界。参见 [ADR 0004](adr/0004-wasm-execution.md)。
- **独立业务组件（M4 已实现）**。企业实例独立保存账户、会话、输入、授权和审计。DKRA 适配器读取部署方提供的固定摘要 wheel，每次创建私有任务目录。子进程在 macOS 只读策略生效后加载独立组件。结果复用 M3 的提交前鉴权及私人产物流程。见 [ADR 0005](adr/0005-dkra-enterprise.md)。
- **个人任务、知识与记忆（M5 已实现）**。PersonalTask 按私人空间保存待办；LibraryEntry 用外键指向自有资源或具体接收授权。列表、检索及原文取回均复核同一套来源条件，匹配摘录按请求生成。单源引用与删除传播规则见 [ADR 0006](adr/0006-personal-library.md)。若以后引入多源摘要，须继承所有来源的权限交集。

- **家庭与团队任务（M6 已实现）**。GroupTask 归属一个共享空间，承办人绑定至一条 Membership。服务端依据当前成员资格、负责人或承办人身份、任务状态及版本控制交接。成员退出时由同一事务回收未完成分配，保留已完成记录。参见 [ADR 0007](adr/0007-group-tasks.md)。

- **组件版本发布（M7 已实现）**。ComponentRelease 将本域稳定名称映射至不可变版本；递增修订构成发布及回退历史。Execution 可选关联启动时确定的发布。目录与执行分别复核当前账户的固定版本许可，重试绑定原始许可。参见 [ADR 0008](adr/0008-local-component-releases.md)。

- **有授权的主动任务（M8 已实现）**。TaskReminder 固定一个人的待办及收件空间。独立调度进程筛出到期计划，在每条投递事务中复核权限和预算。ReminderNotice 关联原计划并记录应投时间和实际投递时间，标题通过源待办读取。参见 [ADR 0009](adr/0009-private-reminder-consent.md)。

数据库访问在受信服务进程内完成，SQLite 运维账户可直接查询全部行。M3 的无宿主导入 Wasm 和 M4 的特定 macOS Python 组件分别验收。分机部署、跨域传输、大规模检索及多源派生权限需另行验证。

## 面向个人与企业的协作工作台

同一套工作台在两个独立实例内运行。Mission 绑定发起人的成员身份、期限和固定参与名单；MissionSeat 保存每个成员明确授权的贡献。成员可以选择自己已完成的一次组件运行作为证据。私人执行端生成适配器许可的投影，团队汇总端只读取该投影并实时复核来源元数据。发起人的验收回执绑定当时的报告版本。[ADR 0014](adr/0014-workspace-missions.md)
