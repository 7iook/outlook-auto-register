# Cloud-Mail Recovery Backend · Independent Review

- 审查对象：`cursor/recovery-backend-factory-68cf`
- 被审 commit：`49528396b4d01ed78485926d9f3ca7e70935dee7`
- 基线：`master` (`e2f203cbf3ddc9fd1a7fcf0ab10224d45a324f88`)
- PR：<https://github.com/7iook/outlook-auto-register/pull/1>
- 审查方式：独立读取 `git diff master...HEAD` 与 `git show 49528396b4d01ed78485926d9f3ca7e70935dee7`，运行指定测试及附加静态/行为探针；未调用 codegraph。
- 敏感信息纪律：未记录或回显已注入值；邮箱 public token 与 API base 只检查“源码无赋值/无字面量”，不记录内容。

## Strengths

- `outlook_api_reg/skymail_mail.py:220-230` 只在本地生成随机前缀加配置域名；仓库生产代码中 `addUser` 唯一命中是 `outlook_api_reg/skymail_mail.py:4` 的禁止调用说明，没有调用表达式。
- `outlook_api_reg/skymail_mail.py:121-151` 按配置路径 POST 收件列表，鉴权头由配置注入，且 `outlook_api_reg/skymail_mail.py:156-196` 复用既有 OTT 提取逻辑。
- `outlook_api_reg/recovery_backend.py:39-67` 定义了小型 `RecoveryBackend` Protocol；`outlook_api_reg/recovery_backend.py:222-237` 有单一工厂注册表，核心 proofs 分配调用已接到工厂。
- `outlook_api_reg/recovery_backend.py:90-103` 覆盖了已拍板的常规优先级：显式主开关、空值回退、双空默认 imap；对应指定测试已通过。
- `.gitignore:103-106` 忽略上游克隆目录，`git ls-files '.vendor/**'` 无输出；新适配器和示例配置中没有提交已注入 token 或 API base。

## Issues

### Critical (Must Fix · blocks merge)

1. `outlook_api_reg/post_register.py:485-486`, `webapp/server.py:1113-1124`, `webapp/server.py:1143-1147`
   - **What**：实现仍新增了按具体后端名分支：proofs 元数据对 imap 写内联条件，Web 启动/状态面对 `cf_domain`、`skymail`、`imap` 写 `if/elif/==`。
   - **Why**：这直接违反成功状态中的“NOT 再写一个硬编码 if 分支”，并使第四个后端仍需修改消费者，注册表没有成为完整 choke point。
   - **How**：把 proofs method、展示信息和兼容状态字段所需元数据放进后端接口/注册描述中，让消费者只读取统一描述，不比较具体后端字符串。

2. `outlook_api_reg/recovery_backend.py:74-87`, `outlook_api_reg/recovery_backend.py:233-237`
   - **What**：显式主开关的归一结果会受本应被忽略的回退变量影响；同时，未知的权威值会在工厂中静默降级成 `ImapBackend`。合成探针得到 `fallback-empty=synthetic-unknown`、`fallback-same=skymail`，另一个探针得到 `selector=bogus`、`factory=imap`。
   - **Why**：同一个显式权威值可因回退变量不同而选择不同后端，或在状态面显示未知名却实际跑 IMAP，破坏“主开关权威”及 SSOT 的可诊断性。
   - **How**：区分“显式主开关归一”和“从回退变量推导”两个来源；显式未知值必须稳定保持并被工厂明确拒绝/判未配置，不能默认实例化 IMAP。

3. `.agent-workspace/.archive/2026-08-28/cloud-mail-adapter/cloud-mail-adapter-decision.md:98-109`
   - **What**：任务清单 T1–T6 的 `files:` 都没有必需的 `path:lines`；T2/T4 没有可执行 verify 命令，T3 使用“同上”，T5 没有 `EXIT=<code>`。
   - **Why**：这不满足 Reviewer Phase 2 的四项 Evidence gate；commit 虽可解析、指定测试虽由本审查复跑成功，也不能替代每个已勾选任务的完整证据。
   - **How**：为每个 `[x]` 项补上自包含的命令与 EXIT、真实 `file:start-end`、commit 和 AC 引用。

4. `.agent-workspace/.archive/2026-08-28/cloud-mail-adapter/cloud-mail-adapter-decision.md:66-75`, `.agent-workspace/.archive/2026-08-28/cloud-mail-adapter/cloud-mail-adapter-decision.md:111-117`
   - **What**：交付 Link table 仍含 `to-build`、泛化函数名及过期行号（例如 `post_register.py:477` 当前不是工厂消费点）；完成记录也没有给出 §0.16 的 producer/consumer 回答。
   - **Why**：链接单元没有全部落到真实 `file:line`，无法作为交付路径证据，按 Phase 6 规则 preview gate 未通过。
   - **How**：用本 commit 的真实定义/生产调用行重写每个表格单元，并在完成记录补齐 §0.16 producer、consumer、最终 sink 与验证回答。

### Important (Should Fix · quality impact)

1. `.env.example:50-54`
   - **What**：示例只写“Cloud+Mail prefix + suffix”，没有提供可复制的完整环境变量赋值项。
   - **Why**：Decision Card 要求补全该后端的环境配置；部署者无法像 imap/cf_domain 一样从 `.env.example` 直接配置新后端，容易出现“代码支持但配置入口不可操作”。
   - **How**：列出完整变量名并保持值为空/安全示例，尤其敏感项只保留空值。

2. `outlook_api_reg/skymail_mail.py:17-27`, `outlook_api_reg/cf_domain_mail.py:176-180`, `outlook_api_reg/cf_domain_mail.py:200-208`, `outlook_api_reg/cf_domain_mail.py:306-313`, `outlook_api_reg/cf_domain_mail.py:323-351`
   - **What**：新后端直接导入另一个具体后端的多个私有 `_...` helper，并为新上游 schema 修改 CF 后端解析器。
   - **Why**：两个适配器形成横向私有耦合；修改 skymail schema 会触碰 cf_domain 模块，削弱后端隔离并扩大回归面。
   - **How**：把真正通用的邮件标准化/OTT helper 抽到中立模块，两个后端只保留各自上游 schema 的适配。

### Minor (Nice to Have)

1. `px_solver/browser_proofs.py:142-145`
   - **What**：未配置提示仍只写“CF 或 IMAP 池”。
   - **Why**：选择 skymail 但配置不全时，用户会得到过期且误导的提示。
   - **How**：复用统一 `missing_config_note()`，不要在浏览器路径维护另一份后端列表。

2. `.gitignore:101`
   - **What**：本轮额外加入 `.ace-tool/`，Decision Card 与用户目标均未要求。
   - **Why**：这是无来源的范围外改动，增加交付噪声。
   - **How**：移除该行，或在任务/交付依据中单独说明其必要性。

## 7-Phase Review

### Phase 1 · Spec Conformance — FAIL

- 无人收件随机地址：通过。`SkymailBackend.allocate_mailbox()` 本地生成地址；指定单测对 Session GET/POST 均设置失败哨兵并通过。
- 禁止 addUser：通过。生产树只命中禁止说明，无调用点；上游只读接口与写接口分离。
- SSOT 优先级：常规四个测试场景通过，但显式值会被回退变量改变、未知值会被工厂静默变成 IMAP，因此整体失败。
- 小接口 + 三后端注册表：定义与主要 proofs 调用已接线，但生产消费者仍比较具体后端字符串，因此“不要再写硬编码 if”失败。
- 无第二套后端开关：通过；选择读取集中在 `recovery_backend.py:90-103`，全局 enable/disable 不是第二个后端选择器。
- 不提交 token / 上游克隆：通过；敏感配置无赋值，`.vendor/` 未被跟踪且已忽略。
- Over-implementation：`.gitignore:101` 的 `.ace-tool/` 无任务来源。

### Phase 2 · Task-Ledger Evidence Gate — FAIL

- commit `49528396b4d01ed78485926d9f3ca7e70935dee7` 可解析且以 master 为祖先，证据探针 EXIT=0。
- 但 T1–T6 均缺 `files: path:lines`；T2/T3/T4/T5 还缺至少一个自包含 verify/EXIT 要素。按 gate 规则这是 Critical。

### Phase 3 · Code Quality — FAIL

- 正向：Protocol 较小，工厂注册集中；无硬编码已注入密钥；`git diff --check` EXIT=0；六个关键生产 Python 文件 AST 解析成功。
- 失败点：工厂对未知名静默选择 IMAP，状态名与实际实现可分裂；生产代码仍有具体后端分支；skymail 依赖 cf_domain 私有解析 helper，边界不是单向中立依赖。
- `SkymailClient.list_mails()` 的异常转换为可轮询状态并保留 `last_error`，本轮不将其判作吞错缺陷。

### Phase 4 · Domain-Model Consistency — not applicable

仓库不存在 `docs/domain/*-model.md`。

### Phase 5 · Upstream Root Cause — FAIL

- 元数据与状态面的后端差异应在工厂注册描述/接口层解决，当前在 `post_register` 与 `webapp` 下游打具体后端补丁。
- 归一化必须知道值来源；当前 `_normalize()` 读取全局回退变量，导致优先级问题在选择根层发生，不能靠消费者补救。

### Phase 6 · Whole-Path Completeness — FAIL

本机 `command -v codegraph` 无输出，故按要求使用 `git grep -n`；以下为排除 `tests/` 与 `px_solver/test*` 后的原始输出。

`git grep -n -e 'get_recovery_backend' -- '*.py' ':!tests/**' ':!px_solver/test*'`

```text
outlook_api_reg/post_register.py:459:    后端由统一工厂 :func:`recovery_backend.get_recovery_backend` 选出（imap / cf_domain /
outlook_api_reg/post_register.py:465:    from .recovery_backend import backend_configured, get_recovery_backend
outlook_api_reg/post_register.py:480:        backend = get_recovery_backend()
outlook_api_reg/recovery_backend.py:233:def get_recovery_backend(name: Optional[str] = None) -> RecoveryBackend:
outlook_api_reg/recovery_backend.py:244:    return get_recovery_backend().configured()
outlook_api_reg/recovery_backend.py:249:    return get_recovery_backend(name).missing_config_note()
px_solver/browser_proofs.py:55:    from outlook_api_reg.recovery_backend import backend_configured, get_recovery_backend
px_solver/browser_proofs.py:59:    backend = get_recovery_backend()
```

`git grep -n -F -e 'recovery_backend(' -- '*.py' ':!tests/**' ':!px_solver/test*'`

```text
outlook_api_reg/cf_domain_mail.py:78:def recovery_backend() -> str:
outlook_api_reg/cf_domain_mail.py:88:    return recovery_backend() == "cf_domain"
outlook_api_reg/external_recovery_pool.py:91:def recovery_backend() -> str:
outlook_api_reg/post_register.py:480:        backend = get_recovery_backend()
outlook_api_reg/recovery_backend.py:90:def recovery_backend() -> str:
outlook_api_reg/recovery_backend.py:233:def get_recovery_backend(name: Optional[str] = None) -> RecoveryBackend:
outlook_api_reg/recovery_backend.py:235:    backend_name = _normalize(name) if name else recovery_backend()
outlook_api_reg/recovery_backend.py:244:    return get_recovery_backend().configured()
outlook_api_reg/recovery_backend.py:249:    return get_recovery_backend(name).missing_config_note()
px_solver/browser_proofs.py:59:    backend = get_recovery_backend()
webapp/server.py:1113:    backend_name = recovery_backend_mod.recovery_backend()
webapp/server.py:1143:    recovery_backend = recovery_backend_mod.recovery_backend()
```

`git grep -n -e 'SkymailBackend' -- '*.py' ':!tests/**' ':!px_solver/test*'`

```text
outlook_api_reg/recovery_backend.py:224:    from .skymail_mail import SkymailBackend
outlook_api_reg/recovery_backend.py:229:        "skymail": SkymailBackend,
outlook_api_reg/skymail_mail.py:199:class SkymailBackend:
```

`git grep -n -e 'allocate_mailbox' -- '*.py' ':!tests/**' ':!px_solver/test*'`

```text
outlook_api_reg/post_register.py:494:            mailbox = backend.allocate_mailbox()
outlook_api_reg/recovery_backend.py:52:    def allocate_mailbox(self) -> Optional[RecoveryMailbox]:  # 取/建一个恢复邮箱
outlook_api_reg/recovery_backend.py:127:    def allocate_mailbox(self) -> Optional[RecoveryMailbox]:
outlook_api_reg/recovery_backend.py:184:    def allocate_mailbox(self) -> Optional[RecoveryMailbox]:
outlook_api_reg/skymail_mail.py:220:    def allocate_mailbox(self) -> Optional[RecoveryMailbox]:
px_solver/browser_proofs.py:60:    mailbox = backend.allocate_mailbox()
```

Wiring 判断：工厂、Skymail 注册项及分配方法均有非测试消费者，不是 E-052 死代码。交付契约中的 success state 与负条件仍保留在 Decision Card `:18`，但 Link table 没有按现实落锚且缺 §0.16 回答，所以本 Phase 失败。

### Phase 7 · Business-Reality / Anti-Solution-Jumping — PASS with scope note

- 新能力对应真实场景：无人值守注册流程为微软 proofs 生成随机域名收件地址并读取 OTT；没有该适配器就无法使用现有 public mailbox 收件模式。
- `RecoveryBackend` 是三种已拍板后端消除流程分支所需的边界，不是为了架构对称而凭空增加。
- 没有复制另一套后端选择开关，也没有调用已存在但被禁止的写接口。
- `.ace-tool/` 忽略规则与该业务场景无关，已列 Minor；其余新接口/字段能追溯到 Decision Card。

## Verification Evidence

指定命令：

```text
$ python3 -m unittest px_solver.test_browser_proofs tests.test_recovery_backend
....................
----------------------------------------------------------------------
Ran 20 tests in 0.199s

OK
```

附加证据：

```text
$ git diff --check master...HEAD
<no output>
EXIT=0

$ git rev-parse '49528396b4d01ed78485926d9f3ca7e70935dee7^{commit}'
49528396b4d01ed78485926d9f3ca7e70935dee7

$ git merge-base --is-ancestor master 49528396b4d01ed78485926d9f3ca7e70935dee7
EXIT=0

$ git ls-files '.vendor/**'
<no output>

$ git check-ignore -v .vendor/
.gitignore:106:.vendor/	.vendor/

$ python3 <AST parse probe>
parsed=6
```

敏感配置源码探针只返回布尔结论：

```text
api-base-literal False
public-token-assignment False
```

## VERDICT
status: NEEDS_CHANGES
critical_count: 4
important_count: 2
minor_count: 2
ready_to_merge: NO
one_line: 核心工厂已接线且 20 项测试通过，但硬编码后端分支、SSOT 来源污染/静默 IMAP 降级以及交付证据门禁缺口仍阻塞合并。
