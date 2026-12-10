# 组件协议 cios/v1alpha1

## M3 本地执行契约

可注册的完整 JSON 清单位于 [components/line-count/manifest.json](../components/line-count/manifest.json)。每个固定版本声明一个能力。注册命令接收清单和本地 WAT 或 Wasm 文件，核查 ABI，将规范化的模块字节和 SHA-256 一并保存。相同名称和版本只允许重复登记完全相同的清单和模块。

M3 个人域支持的适配器为 wasm-text-i32/v1，信任域为 local。输入模式 cios.private-text/v1 指向调用者的一条私人资源。网关将 UTF-8 文本复制到组件独占线性内存的零地址，然后调用 run(length: i32) -> i32。输出模式 cios.signed-integer/v1 将有符号结果编码为 JSON 对象，例如 `{"value": 2}`。组件只需导出 memory 与 run，所有宿主导入均拒绝。权限为 resource.read.input、artifact.write.output；输出由网关提交至调用者的空间。

版本条目和一次调用许可各有独立 UUID。run UUID 标识临时执行上下文，不授予任何可跨任务使用的凭证。POST 以 space、component、resource 和 requestId 指定一次执行，主体取自登录会话。执行前及结果提交前复核输入归属和原许可。占用上限为四个活动任务；在进程异常退出后，下次调用或运行查询会关闭超过十秒租期的遗留任务并记录审计。

每个模块限 64 KiB，内存初始 1 页，最大 2 页（128 KiB），指令燃料 500,000，子进程时限 5 秒。规范签名及限额在注册和运行时均校验。稳定失败码包括 FUEL_EXHAUSTED、TIMEOUT、TRAP、INVALID_MODULE、INTEGRITY_FAILURE、RUNTIME_FAILURE、ACCESS_REVOKED。失败和取消均无输出产物。调用权限与共享读取权限分开，M2 的共享资源不进入该适配器。

## M4 企业域 DKRA 契约

登记使用 [0.2.0 清单](../components/digital-key/manifest.json) 或 [0.5.0 清单](../components/digital-key/0.5.0/manifest.json) 及对应的独立 wheel。CIOS 通过 dkra-events-macos/v1 在企业域调用该版本的 analyze-events 能力。输入源为一份私人资源，逐行满足 dkra-event/1 格式。输出由真实 schema 1 报告投影为 cios.dkra-summary/v1。首次接入见 [ADR 0005](adr/0005-dkra-enterprise.md)，两版本共存、授权与回退见 [ADR 0012](adr/0012-dkra-050.md)。

CIOS_DKRA_WHEEL 可指向一个 wheel，或含已核准发行包的目录。目录模式按已核准清单的版本定位原名 wheel。登记时和每次运行前校验整包摘要，调用者不能覆盖路径、命令、密钥、输出目录或域。启动阶段在本次目录生成 input.jsonl，工作进程以固定程序化入口调用 analyze，不传 source 或 build_receipt。相同源资源、相同许可及相同 requestId 复用原产物；不同执行拥有不同映射密钥。

成功产物包含 result、reportSchema、logSha256、rulesSha256、lineCount、eventCount、sessionCount、evidenceLines、candidateRules。候选等级保留独立组件原值。结果记录省略完整事件、原始属性、自由文本和映射密钥。输入样例位于 [example.jsonl](../components/digital-key/example.jsonl)。

注册失败由管理命令指出清单或发行包不符。执行阶段扩充错误码 PROFILE_UNAVAILABLE、PACKAGE_UNAVAILABLE、INTEGRITY_FAILURE、ISOLATION_UNAVAILABLE、INVALID_INPUT、INVALID_OUTPUT 和 COMPONENT_FAILURE；复用 M3 的 TIMEOUT、RUNTIME_FAILURE、ACCESS_REVOKED。失败或取消均无产物。包缺失、操作系统不支持和策略加载失败不会触发本机无隔离执行。

## M7 发布契约

组件版本由注册产生不可变 UUID。组件名称可选择开通本域发布历史，每个修订绑定一个确定版本。同名升级要求相同主版本和相同运行契约，数字版本必须升高。回退目标须属于同名历史并低于当前版本。清单兼容检查覆盖能力、模式、权限、适配器和预算。具体实现的结果差异由业务样例验收。两个合成版本的清单及模块见 components/line-count 和其 1.1.0 子目录。

目录发现、发布指向、固定版本调用许可为三个独立判断。按名运行的响应包含实际 component UUID、version、sha256 和 release UUID。run、产物和许可经既有存储关联。分发操作和客户端调用示例见 [README](../README.md)。

## 供协作报告引用的证据

企业域 0.5.0 的固定版本运行入口另支持 `{"example":"synthetic-ble","requestId":"<UUID>"}`。它定位部署内置的合成 JSONL，在调用者空间复用内容相同的有效输入，首次使用时创建。两种输入方式互斥。创建样例与登记运行在同一事务内，仍核对所在空间、固定版本调用许可和执行容量。同一请求重试沿用原输入及产物。按名发布入口继续要求提供资源。

运行成功并不自动发布产物。成果所有者在目标中显式确认后，运行网关提供组件名、版本、组件制品 SHA-256 和完成时间。受审查的适配器可再投影整数指标。Wasm 投影 value，Digital Key 投影 eventCount 和 sessionCount。协议层不接受客户端填写的运行状态、指标或证据对象。团队报告使用已确认投影并复核来源有效性。[ADR 0014](adr/0014-workspace-missions.md)
