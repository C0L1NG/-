# 新一轮代码审查与架构优化方案

审查日期为 2026-11-18。提交基线为 `f54752a`，同时检查当前工作区。此次仅新增审查交付材料，业务源码未改动。前一轮提出的整改不能视为已经实施，当前源码仍可复现下列问题。

## 结论与处理顺序

优先修复提前退款仍能发放可提现佣金的窗口，并补齐当前提交缺失的源文件。随后统一写事务身份复核、客户端会话清理与分页刷新，再开展按领域的模块拆分。

保留现有 Python 模块化单体、独立恢复 Worker、PostgreSQL 事务与 Next BFF。现有 API 路径、金额字符串和二级分润契约继续作为迁移验收基准。架构拆分要围绕事务、身份和状态的职责边界推进。

## 已复现问题

### R9-01 / P1 / 先到的退款证据不能阻止后来付款结算

位置在 [payments.py](../../python_backend/app/payments.py:118)、[付款处理](../../python_backend/app/payments.py:244)、[结算前置条件](../../python_backend/app/commission.py:86)。

复现过程使用一次性数据库。有效退款通知先于本地订单入库，inbox 保留通知并记录 ORDER_NOT_FOUND。随后补建同一 UUID 的订单，接收付款通知。利润 100 元被正常分成，代理余额增加 70 元，refund_pending 仍为 false，退款 inbox 仍为 failed。该代理随后成功提交 70 元提现申请，状态为 pending。

退款保护仅在接收通知时已经找到订单的情况下设置。后续付款结算只检查订单上的标志，没有关联此前收到的退款事实。恢复 Worker 之后可能处理退款，但此前存在佣金可用窗口。本轮证明了错误结算和提现申请成功，未执行真实渠道出款。

方案将订单创建、付款、退款、手工重结算统一到按订单串行处理的应用服务。订单尚不存在时，可使用按订单键的事务锁或持久化事件聚合记录。结算前处理该订单已经接收并验证的退款证据，并核验渠道、金额和事件身份。仅新增一次 inbox 查询仍会留下并发窗口。

验收覆盖 refund→建单→paid、并发 paid/refund、重复通知、Worker 重放、无效金额退款、手动 settle。有效提前退款不得产生可提现佣金，最终余额、分录和订单状态一致。

### R9-02 / P1 / 当前 Git 提交无法独立构建

位置在 [admin-dashboard.tsx](../../web/components/admin-dashboard.tsx:3)、[agent-home.tsx](../../web/components/agent-home.tsx:4)、[wallet-summary.tsx](../../web/components/wallet-summary.tsx:5) 与 [.github/workflows/checks.yml](../../.github/workflows/checks.yml:64)。

`admin-metrics.tsx`、`money.tsx`、`check_review7_ui.py` 和 `test_review7_regressions.py` 存在于工作区但未纳入 Git。当前工作区 Web build 通过。用 git archive HEAD 导出的独立目录构建则失败，明确提示找不到 ./admin-metrics 和 ./money；同一提交的 CI 还调用了缺失的 check_review7_ui.py。

方案先将实现所需文件、对应回归与配置形成完整提交，再验证仅凭该提交的干净检出即可安装、构建和运行 CI。不要把本地生成目录或未跟踪文件作为部署前提。合并前强制执行 clean-checkout 构建和部署包校验。

验收要求全新检出可构建 Web 和展示版，并且所有 CI 命令引用的文件存在。当前本机能运行只能证明工作区完整。

### R9-03 / P2 / 在途敏感写入可越过身份撤销时点

位置在 [security.py](../../python_backend/app/security.py:73)、[finance_accounts.py](../../python_backend/app/routers/finance_accounts.py:52)、[payout_accounts.py](../../python_backend/app/payout_accounts.py:12)。

HTTP 请求先完成鉴权，随后等待用户行锁。期间管理员将用户设为停用并增加 token_version，提交后原请求仍返回 200，创建 verified=true 的微信零钱收款账户。旧 token 随后发出的新请求正确返回 401。

这是在途请求的撤销窗口。鉴权读取结束后只传 UUID，写服务获得锁后没有再次核验完整身份。方案把 Identity 的 userId、role、tokenVersion 传到敏感应用服务，在同一写事务中锁定执行者并重新校验。先覆盖收款账户、提现申请和审核，再覆盖管理操作。参考 create_ticket 已有的事务内身份复核方式，统一锁顺序避免新死锁。

验收采用“请求鉴权→暂停→停用/退出/角色变化→恢复写入”，要求无敏感写入落库。

### R9-04 / P2 / 加载多页后刷新，交易列表遗漏新单和早期页状态变化

位置在 [agent-ledger.tsx](../../web/components/agent-ledger.tsx:104)、[admin-mobile-audit.tsx](../../web/components/admin-mobile-audit.tsx:82)。

Chrome 实测加载两页共 16 笔后，服务端新增第 17 笔，再点击刷新。请求页号为 [1,2,2]，总数显示 17，列表仍为 16 行，新单不可见。当前刷新只重取最后一页并按 ID 合并。早期页的退款状态也可能继续显示旧值。

方案将加载更多与刷新分开。刷新应重取已加载页并整体替换，或明确回到第一页并提示用户；选中记录按 ID 更新。后续提供稳定排序的游标分页，对实时插入给出明确的新交易提示。仅引入查询库不足以自动解决分页语义。

验收覆盖头部插入、第一页退款冲正、当前页更新、筛选切换、响应乱序和详情打开时刷新。

### R9-05 / P2 / 原生小程序退出后残留上一账户财务缓存

位置在 [profile/index.js](../../miniprogram/pages/profile/index.js:50)、[home/index.js](../../miniprogram/pages/home/index.js:13)、[ledger/index.js](../../miniprogram/pages/ledger/index.js:15)。

Node VM 模拟真实页面生命周期，退出后返回已加载首页，得到 loggedOut=true、visibleBalance=1234.56、hidden=false、visibleRecords=1。退出只清理“我的”页面；首页请求失败后保留此前 overview/items，仍能显示旧账户资金。

方案建立会话 epoch 和统一退出通知。退出、401/403、账号变化时清理全部敏感缓存并进入认证入口；普通网络失败保留当前同一身份的已加载数据。覆盖首页、团队、明细、提现以及所有异步回写。

验收在各页预先加载数据，退出并逐页返回，再换账户登录，均不得显示或回写旧身份数据。原生端还需要微信开发者工具与真机复核。

### R9-06 / P2 / Web 金额隐私设置刷新后失效

位置在 [agent-context.tsx](../../web/components/agent-context.tsx:96)、[withdrawal-panel.tsx](../../web/components/withdrawal-panel.tsx:77)。

Chrome 实测隐藏余额后整页刷新，金额重新可见。hidden 只存在内存中，原生端已持久化该偏好。此外提现恢复提示与成功提示直接拼接金额，未全部遵循 hidden。

方案建立统一金额隐私偏好，初始化读取前保持隐藏，处理 storage 不可用及跨标签同步。账户卡、详情、通知、提现结果均使用同一格式化规则。

验收隐藏后刷新、重开、路由切换、提现结果恢复，确保全链路一致。

### R9-07 / P2 / 对账遗漏没有退款业务记录的冲正分录

位置在 [reconciliation.py](../../python_backend/app/reconciliation.py:208)、[退款核对分支](../../python_backend/app/reconciliation.py:425)。

故障注入实测在已结算订单上使用底层 move_account 写入 10 元 refund 分录，但不创建 Refund 业务记录，对账返回 []。这检验维护或代码故障后的检测能力，未证明正常 HTTP 流程可直接构造该状态。

当前孤立分录检查仅要求订单存在；退款金额校验仅在 Refund 存在时运行。方案补齐业务记录→分录和分录→业务记录的双向校验，校验金额、收款人和状态，并验证未退款订单不存在 refund 分录。

验收包括无 Refund 的冲正、无分录的 Refund、错误受益人、错误金额和已退款状态缺失业务记录。

### R9-08 / P3 / 已拒绝收款账户仍计入待核验数量

位置在 [finance_recovery.py](../../python_backend/app/routers/finance_recovery.py:86)、[待核验列表](../../python_backend/app/routers/finance_accounts.py:149)。

数据库实测拒绝一个银行账户后，待办 unverifiedAccounts=1，实际 pending 列表为 0。概览按 verified=false 统计，而列表按 status=pending。

方案共享状态过滤条件，按 pending 计算真正可处理的任务。验收创建、通过、拒绝及再次申请各状态。

### R9-09 / P2 / 同订单号并发重试返回不一致结果

位置在 [finance_orders.py](../../python_backend/app/routers/finance_orders.py:58)、[插入操作](../../python_backend/app/routers/finance_orders.py:76)。

探针用屏障使两个相同参数的请求同时完成“订单不存在”查询，最终一个成功，另一个 IntegrityError，经现有异常处理返回 409 DATA_CONFLICT。数据库约束阻止了重复订单，但接口没有满足相同请求返回同一订单的幂等预期。普通短事务并发首次未触发，强制合法交错后可稳定复现。

方案用 INSERT ON CONFLICT 后回读比较，或按订单号锁定，保证相同参数返回同一订单，不同参数返回 ORDER_NUMBER_CONFLICT。测试必须覆盖跨代理、金额不一致和事务回滚。

## 目标架构与实施拆分

建议保持一个仓库和一个 Python 业务部署单元。按领域组织，先定义调用边界，再移动文件。

```text
python_backend/app/
  api/                   # HTTP 参数、错误映射、响应契约
  domains/
    identity/            # 登录、绑定、角色、会话撤销
    orders/              # 幂等建单、归属快照、状态机
    payments/            # 验签适配、inbox、重放与事件排序
    ledger/              # 分润、余额变动、冲正、对账
    payouts/             # 收款账户、提现、核验和审核
  queries/               # 只读概览、团队、活动和审计
  infrastructure/        # 数据库、微信/商户网关、日志
  worker.py              # 调度上述应用服务

web/
  app/                   # 路由、页面组合和 BFF
  features/
    admin/               # overview / network / audit / treasury
    agent/               # account / ledger / team / promotion
    withdrawals/         # intent 恢复、提交与未知结果处理
  shared/
    api/                 # 客户端、错误分类和生成契约
    session/             # 身份 epoch、退出、缓存与隐私
    ui/                  # Money、Button、Surface、Status、Sheet
```

Python 应用服务拥有事务。HTTP 路由和 Worker 调用同一用例，禁止各自重写状态规则。保留 Decimal、归属快照、行锁、唯一约束和不可变流水。按领域拆模型与 schema 时保留集中 metadata 与兼容导出，确保 Alembic 注册完整。

前端先集中资源生命周期，再拆大组件。`admin-treasury` 574 行、`admin-dashboard` 564 行、`agent-profile` 485 行，已经混合数据请求、状态、权限提示和展示。优先提取分页资源、会话清理与提现 intent，再迁移 JSX 到领域组件。Web、小程序共享接口契约、金额规则和状态测试向量，各自保留适合平台的视图与存储适配。

视觉沿用当前用户确认的 Wise 参考。将硬编码颜色、重复 native WXSS 和加载状态逐步收敛到设计变量与公共组件，补充移动/桌面及错误态截图基准。

## 建议拆成五批可独立验收的改动

1. **交付与资金阻断**。补齐 Git 缺失文件；修 R9-01 并覆盖退款乱序、重复和并发；修并发建单先查后插竞态，使用唯一约束配合冲突后回读比较。参数相同返回同一订单，参数不同返回明确冲突。优先完成后再发布新版本。
2. **身份与对账**。修 R9-03、R9-07、R9-08；对敏感写服务统一 Actor 与锁顺序；每项都有可复现的故障/并发测试。
3. **客户端数据生命周期**。修 R9-04、05、06，统一查询状态、会话清理、隐私规则和提现状态 hook；同时测试 Web 与 native。
4. **模块化整理**。按领域拆大组件和服务，保持现有 API 契约。每次只迁移一条完整业务路径，并用导入边界检查阻止跨领域直接修改钱包。
5. **上线与容量验收**。验证公网入口总限流、支付/微信真实沙箱、原生真机、备份恢复和外部告警；再做多团队、多代理、退款与提现混合容量测试。

## 容量与部署需要继续验证的事项

- 结算事务都会更新同一平台钱包行，天然存在串行点。当前 1,000 笔合成订单、并发 16 的本机基线约 197.21 笔/秒、P95 139.17ms，对账差异 0。该数据只用于比较后续版本，不能承诺生产 SLA。先记录锁等待与慢查询，再决定是否需要投影余额或汇总优化。
- Worker 每 300 秒全量对账，网络排行含跨订单聚合；应做 1 万、10 万及百万历史量 EXPLAIN/耗时测量。可按日增量聚合并定期全量审计，避免未经测量就引入缓存一致性问题。
- 旧 team-tree 接口仍整体加载全网，保留兼容入口时需要访问预算、规模上限或异步导出策略。
- BFF rate_client 可由客户端轮换，账户级计数有效，但公网总量防护依赖边缘代理。README 已提出此要求，本轮把它列为部署验收缺口。需验证可信来源链、IP/全局预算及密码哈希并发上限。
- Worker 通过日志输出异常，仍需验证实际告警接收、重试积压、支付恢复与对账异常的值班闭环。

## 本轮实测与边界

- Python 137 passed、0 skipped，PostgreSQL 16 临时库，--require-database。
- JS 与原生逻辑 37 passed。Ruff、格式、OpenAPI、TS 契约和设计变量检查通过。
- 当前工作区 Web 生产构建通过。独立导出 HEAD 构建失败，原因见 R9-02。
- 实际 Next→FastAPI→PostgreSQL 验证通过，覆盖 Cookie、身份、请求体上限、限流、退出与 Worker 首轮恢复。
- 现有 Chrome UI 回归通过，无页面脚本错误，375/430px 无横向溢出。新增探针另行复现分页和隐私问题。
- 备份恢复验证通过，表结构对象一致，5 笔订单、退款与提现动作恢复，对账差异 0。
- 本轮没有执行真实支付渠道转账、微信真机验收、生产规模压测或公网边缘安全验收。上述内容是后续验收任务。

[证据目录](evidence/review9/)。资金和客户端故障探针使用合成数据。测试通过与本轮发现并存，说明需要补充场景覆盖。
