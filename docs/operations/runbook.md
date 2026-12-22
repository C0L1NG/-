# 运行、迁移与恢复手册

适用版本为 Alembic `20261223_tenant`。先按[租户上线手册](tenants.md)绑定数据库并使用独立项目名、配置目录、域名、端口和备份。下方旧单实例示例不可直接复制到多商户宿主机。生产升级前先完成[动态码、商户接入与复核岗位准备](commerce.md)，升级后重新执行 `scripts/runtime-grants.sql`。API、恢复任务和 Web 分别运行。

## 本轮升级注意事项

1. 在备份副本先运行下列只读检查。若出现异常，按流水 ID 核对原始业务凭据。迁移遇到同类异常会中止，不会修改历史流水。
2. 按下文发布顺序升级数据库，给运行角色授予新表 `payout_destination_access` 的查询和新增权限。这个表仅保留提现单、经办人、版本和时间。
3. 暂停人工付款，协调更新 API、恢复任务和 Web，要求经办人关闭旧标签页再重新进入。两个详情接口的 `accountReference` 改为脱敏尾号。经办人点击复制时由 `POST /api/admin/withdrawals/{id}/destination` 核验版本及付款资格。旧前端不兼容新的复制流程。实际出款前仍需确认交易状态，已发生的渠道结果应如实登记。
4. 复查上线前已耗尽重试的退款通知。若订单已冲正，逐笔比对渠道退款号和金额，匹配后用原事件核查并补录处理结果。新逻辑仅在处理迟到支付时同步更新对应的退款事件，迁移不会批量重放历史通知。
5. 团队榜对账使用相同 UTC 期间且不带搜索条件。将所有一级团队业绩与“绑定前独立业绩”相加后再对比全网汇总。不能叠加子节点个人业绩。

```sql
SELECT id, kind, amount, balance_delta, debt_delta
FROM wallet_movements
WHERE (kind = 'refund' AND (debt_delta < 0 OR debt_delta > amount OR balance_delta > 0))
   OR (kind IN ('commission', 'withdrawal_release')
       AND (debt_delta < -amount OR debt_delta > 0 OR balance_delta < 0));
```

## 数据库迁移

从根目录运行，使用已配置的服务端 DATABASE_URL；命令不会打印密码。迁移用户需要 DDL、创建临时校验 schema 的权限。应用使用独立 schema，不与其他应用混放表。

```bash
python_backend/.venv/bin/python python_backend/tools/migrate.py upgrade
python_backend/.venv/bin/python python_backend/tools/migrate.py check
```

新空库执行完整基线及后续增量。旧库先创建备份并在副本演练，再执行：

```bash
python_backend/.venv/bin/python python_backend/tools/migrate.py adopt-prisma
python_backend/.venv/bin/python python_backend/tools/migrate.py upgrade
python_backend/.venv/bin/python python_backend/tools/migrate.py check
```

接管逐类核对列、类型、默认值、NULL、约束、索引、enum、函数和触发器。若存在 `_prisma_migrations`，还核对已完成历史和 SHA256。结构或历史不符时拒绝 stamp；不能通过删表、清空数据或手工 stamp head 绕过。接管只记录基线版本，不重放建表和期初入账。所有新增迁移只进入 `python_backend/migrations/`。

升级使用数据库事务及部署互斥锁，升级后再次验证完整结构；旧 SQL 文件的外层 BEGIN/COMMIT 由运行器移除，使事务由 Alembic 统一控制。财务迁移禁止破坏性 downgrade。失败后先确认事务回滚、版本和差异，再修复迁移或从演练过的备份恢复。

运行时默认 statement_timeout=60000ms、lock_timeout=5000ms、idle_in_transaction_session_timeout=60000ms。大库维护窗口可在迁移专用 DATABASE_URL 加 `statement_timeout=900000&lock_timeout=10000`；每项须为 1..3600000ms。不要为日常 API 永久关闭超时。

## 发布顺序

1. 在生产副本跑接管/升级、结构检查、财务对账并核对历史余额。
2. 构建固定依赖版本的 API、worker 与 Web，保留上一版可回退镜像。
3. 确认备份可恢复后运行迁移任务；失败时停止发布，不放行新版 API。
4. 启动 API，检查 `/health/ready`；它验证数据库和迁移版本。
5. 启动独立 worker，检查两个任务成功周期及待处理队列。
6. 启动 Web，验证管理员登录、代理票据兑换、资金查询和只读审计；再开放流量。

小程序候选版本使用相同的提交号运行 GitHub Actions 的 **Compile WeChat release candidate**。在仓库配置两套测试小程序的变量 `AGENT_WX_CI_APP_ID`、`ADMIN_WX_CI_APP_ID`，以及对应的 CI 私钥 Secrets `AGENT_WX_CI_KEY`、`ADMIN_WX_CI_KEY`。工作流调用官方 `getCompiledResult` 生成本地编译产物。两个工程编译完成后，用测试设备核对登录及审计展开。日常 CI 同时运行 WXML 绑定检查，发现未闭合表达式即报错。[微信小程序 CI 文档](https://github.com/wechat-miniprogram/miniprogram-ci-dist#获取本地编译后的代码包)

API 与 worker 共用数据库，worker 仅需运行账户 DSN。Next 与 API 使用同一 BFF_CONTEXT_SECRET。Web 两个 API 地址指向现行 Python 服务，WEB_ORIGIN 是浏览器实际 HTTPS origin。数据库、JWT、BFF、渠道签名分别使用独立随机秘密。

## CI 与镜像发布

普通分支、PR 和手动检查只做验证。运行 `bash scripts/check-stack.sh` 可在本机复现容器作业，需要 Bash、Docker Compose v2.24+、OpenSSL、Python 3.10+。脚本生成随机项目名、临时密码与回环端口，使用独立数据卷，退出时清理该项目的容器与卷。若已构建，可传入 BACKEND_IMAGE 和 WEB_IMAGE，追加 `--no-build`。测试失败会输出合成环境的容器状态、健康记录与日志。

容器检查从空库执行迁移与结构校验，用受限角色启动服务。API 的 `/health/ready` 需要访问数据库并核对版本。每个 worker 在本容器中记录两项任务成功时间，启动时清空旧记录，支付恢复超过 90 秒或财务审计超过 900 秒未成功会使健康检查失败。Web 就绪后从宿主机检查四个页面和两条鉴权代理。Docker 标记 unhealthy 后仍需由监控告警并排查原因。

正式版本使用已合入 main 的提交，推送形如 `v1.2.3` 的新标签。建议在仓库保护版本标签，限制创建和移动权限。GitHub Actions 会等待两个 Python 版本、前端、两个小程序的自动化测试、展示站构建和 Compose 检查全部通过，在独立发布任务中校验标签、提交号和 main 历史。该任务通过 GITHUB_TOKEN 把已测试的 Linux amd64 镜像原样推到 GHCR，并创建 GitHub Release。仓库须允许写入 Packages 和 Releases。标签不能复用。单个镜像推送失败时可能留下部分镜像，以完成的 Release 为准。

`bash scripts/check-release.sh` 在临时 Git 仓库模拟推送与打包，使用真实 Compose 校验解压后的镜像引用。它不会访问外部仓库。该流程不接管生产服务器或微信上架。

## Docker 安装与更新

生产先按[支付、备份和监控验收](production.md)设置 APP_ENV=production、收款入口及部署参数。微信支付直连使用该文档的双文件 dc 函数和 opts，下方单文件示例适用于可信网关。

从 GitHub Release 下载 `folio-deploy.tar.gz` 和 `SHA256SUMS`，在独立目录校验并解压。检查 REVISION 是否对应目标提交。私有镜像需提前登录 GHCR，并具备包读取权限。

```bash
sha256sum -c SHA256SUMS && tar xzf folio-deploy.tar.gz
cat REVISION release-images.env
```

复制 `.env.example` 到部署目录之外受保护的配置文件，权限设为 600。填写 POSTGRES_PASSWORD、COMPOSE_DATABASE_URL（commission_app）、COMPOSE_MIGRATION_DATABASE_URL（迁移所有者）、JWT_SECRET、BFF_CONTEXT_SECRET、AGENT_REFERRAL_BASE_URL 和 WEB_ORIGIN。两个 DSN 以 database 为主机名，密码需 URL 编码。替换示例值并配置实际渠道。生产 WEB_ORIGIN 使用外部 HTTPS 地址。API 与 Web 默认仅绑定 127.0.0.1 的 3000 和 3001 端口，由反向代理提供公开域名。

以下示例在同一个 Bash 会话、解压后的根目录运行。已有实例必须沿用原 Compose 项目名及数据卷，更新前完成备份恢复演练、暂停写入和旧 worker。使用干净的 shell 避免同名变量覆盖配置。

```bash
set -euo pipefail
unset BACKEND_IMAGE WEB_IMAGE
opts=(-p commission --env-file /etc/folio/production.env --env-file release-images.env)
dc() { docker compose "${opts[@]}" -f compose.yaml "$@"; }
dc config --images
dc pull migrate web
dc up -d --wait --wait-timeout 90 database
dc run --rm --no-deps migrate
dc run --rm --no-deps migrate python tools/migrate.py check
```

从源码构建时，去掉上面第二个 `--env-file release-images.env`，将 `dc pull migrate web` 换成 `dc build migrate web`。API 和 worker 共用迁移任务所用的后端镜像。

首次部署由数据库负责人创建受限 LOGIN 角色 commission_app，使用安全渠道设置与运行 DSN 对应的口令。已有数据库按接管流程处理。每次升级后复核并执行 [运行账户授权](../../scripts/runtime-grants.sql)，独立运维账户按下文另行授权。运行角色不拥有表，不授予 DDL 或修改历史财务日志的权限。

```bash
dc exec -T database psql -X -U postgres -d commission -v ON_ERROR_STOP=1 < scripts/runtime-grants.sql
bash scripts/start-stack.sh "${opts[@]}"
dc ps --all
```

启动脚本只用已准备的镜像，等待迁移成功、API、worker 和 Web 全部健康，再执行与 CI 一致的 HTTP 验证。验证成功后按上文复核业务再开放流量。失败时保持维护状态，用 `dc logs --tail 100 migrate api worker web` 排查，分享日志前先脱敏。禁止使用 `down -v`。只有确认旧版兼容当前数据库结构时才切回上一份发布包，否则按恢复流程还原已验证的备份。

## 资金处理规则

- 可信网关与微信支付直连均支持全额支付和全额退款。浏览器提交的支付结果不能作为入账依据。
- 收到有效退款后建立持久化订单保护，并与相关钱包的付款认领串行化。待核对期间，相关代理和平台不能新建提现或开始付款；已开始的渠道操作必须核对真实结果再记录。
- 退款先到时，后到支付在同一事务中完成退款归并，不产生中间可用佣金。重复事件保持幂等。若缺钱包或数据不一致，证据保留在 inbox，修复后重试。
- 提现请求超时属于结果未知。Web/原生端保存原编号和原始内容，查询本人 `withdrawal-intents?key=…` 或原样重试；不能生成新编号“再试一次”。
- 银行账户更换创建待核验版本，核验通过后切换未来申请；旧提现继续引用旧账户。驳回不影响当前有效账户。平台不保存完整银行卡号，只使用付款保管服务的引用。
- 已知真实付款不会因为退款而被抹除；账上追偿继续展示并阻断新的付款。
- 停用管理员时，`account-status` 列出其仍处理中且需要交接的提现。另一位有效管理员在资金工作台打开该单，填入渠道查询编号和核对情况后接手。交接保留冻结余额、旧经办人和操作历史。只有渠道明确成功或失败才确认结果，渠道状态未知时继续核查。

## 恢复任务、对账与告警

```bash
cd python_backend
.venv/bin/python -m app.worker
.venv/bin/python tools/ops.py retry-payment-events --limit 100
.venv/bin/python tools/ops.py reconcile
```

恢复每 30 秒执行；对账独立每 5 分钟执行。对账验证业务分配、实际钱包变动及余额，历史 opening 有明确截止时间；订单与退款扫描分批处理，避免一次把全部订单加载到 Python。

老板资金中心的“系统运行与对账”提供 worker 最近成功时间、重试耗尽数量、差异及认领。认领互斥；认领不等于已修复，只有完整对账不再发现该差异才自动关闭。手工 reconcile 同样更新差异状态。

外部监控应消费服务日志并配置：恢复任务成功超过 90 秒未更新、对账超过 900 秒未更新、5 分钟以上待处理通知、重试耗尽、资金差异与 5xx/锁等待。告警目的地、值班责任和 RPO/RTO 由部署负责人登记。仓库不内置外部收件地址，也不会自动向其他人发送通知。

日志记录请求编号、异常类型和调用位置，不记录口令、JWT、SQL 参数或异常原文。客户/账户明细仅通过受保护的管理员接口查看。

## 备份与恢复演练

生产使用加密、异地、受限访问的 PostgreSQL 备份，并根据目标 RPO 配置 WAL/PITR；备份成功必须结合实际恢复验证。恢复先进入隔离环境，运行迁移 check、reconcile 和关键余额核对，再由发布流程切换流量。不能只根据备份文件存在就视为可恢复。

本仓库提供一次性演练，**只接受库名以 `_test` 结尾的 TEST_DATABASE_URL**。在该 PostgreSQL 容器内使用 pg_dump/pg_restore，恢复到另一个随机测试数据库，比较结构、迁移版本、订单和资金对账，结束后清理测试库。

```bash
TEST_DATABASE_URL='postgresql://postgres:postgres@127.0.0.1:55439/commission_test' \
  python_backend/.venv/bin/python python_backend/tools/check_restore.py \
  --docker-container commission-hardening-test --output /tmp/restore-proof.json
```

本地合成数据演练证明流程可用，不代表生产备份、生产权限或真实支付渠道已验收。

## 发布前验证

```bash
cd python_backend
TEST_DATABASE_URL='postgresql://USER:PASSWORD@localhost:5432/commission_test' \
  .venv/bin/python -m pytest -q --require-database
```

此外检查生成的 TS/OpenAPI、设计 token、JS/原生生命周期、Web/展示构建、真实 BFF 链与浏览器故障回归。CI 配置了 Python 3.12/3.14；远程 CI 是否通过以实际运行结果为准。

性能基线使用下方「压测与展示包」中的命令。平台钱包仍按行串行更新，监控结算和退款尾延迟时同时观察获取连接、锁相关语句及对账结果。

## 多端验收边界

Web 浏览器回归使用受控 API 故障；真实数据库/权限另测。静态展示使用虚构数据，不提交资金操作。两套小程序共享设计变量，但原生组件保留各自平台生命周期。微信登录、扫码首绑、太阳码、保存海报、web-view 与真实转账仍需持有效 AppID/商户配置在开发者工具和真机验收。

### 20261212 收款账户归属与对账交接

升级前备份数据库，暂停旧版写入和恢复任务。按以下查询清点存量收款账户，核对历史提现与渠道核验记录。没有同一所有人唯一资金归属的记录会被保留并退役，通知相关用户重新绑定和核验。历史提现仍引用原收款账户，勿将旧申请改绑新账户。

```sql
SELECT a.id, a.user_id, a.status, array_agg(DISTINCT w.account_scope) AS scopes
FROM payout_accounts a LEFT JOIN withdrawals w
  ON w.account_id = a.id
GROUP BY a.id HAVING count(DISTINCT w.account_scope) <> 1 OR bool_or(w.user_id <> a.user_id);

-- 单独复核曾跨角色使用的账户及当前角色与历史资金归属不同的账户
SELECT w.user_id, u.role, w.account_scope, count(*) AS requests, sum(w.amount) AS amount
FROM withdrawals w JOIN users u ON u.id = w.user_id
WHERE w.account_scope <> CASE WHEN u.role = 'admin' THEN 'platform' ELSE 'agent' END
GROUP BY w.user_id, u.role, w.account_scope;
```

升级到 20261212_finance_scope 后，按上方授权段为运行角色补充 reconciliation_claims 的 SELECT、INSERT 权限。核对 account_scope = 'unassigned' 的账户清单，执行对账并检查结果，再恢复服务。发现异常时保留新表和审计记录，在隔离库中验证备份后再决定恢复方式。

停用经办人前检查 account-status 列出的提现和对账差异。后继管理员在“系统运行与对账”里接手，交接记录写入 reconciliation_claims。发现凭据冲突时按提现单号与渠道核对，保留原始记录，修复后由下一轮对账关闭差异。

### 20261215 存量账户与资金凭据

升级前暂停写入、支付恢复任务和渠道付款，备份并在隔离库验证恢复。若起始版本早于 20261212，先按上一节清点，再在副本中迁到 20261212_finance_scope。停写期间执行下列只读查询，保存按类型和状态汇总的受影响数量，复核每笔在途单后再决定升级时间。只在受控环境保存明细。

```sql
WITH affected AS (
  SELECT a.id,a.provider,a.status
  FROM payout_accounts a
  WHERE a.status IN ('active','pending') AND (
    a.provider='bank' OR NOT EXISTS (
      SELECT 1 FROM users u
      WHERE u.id=a.user_id AND u.wechat_open_id=a.account_reference
        AND a.account_scope=CASE WHEN u.role='admin' THEN 'platform' ELSE 'agent' END
    )
  )
)
SELECT a.provider,a.status,count(DISTINCT a.id) AS accounts,
       count(w.id) FILTER (WHERE w.status='pending') AS waiting,
       count(w.id) FILTER (WHERE w.status='processing') AS processing,
       coalesce(sum(w.amount) FILTER (WHERE w.status IN ('pending','processing')),0) AS in_flight
FROM affected a LEFT JOIN withdrawals w ON w.account_id=a.id
GROUP BY a.provider,a.status;
```

- 旧库没有独立的银行卡核验身份快照。无论历史申请成功、驳回或从未申请，升级到 `20261215_ledger_guards` 都会停用存量生效及待审银行卡，也会停用身份或角色不符的微信账户。通知受影响用户重新提交保管凭据并核验。旧申请继续引用原账户，严禁把旧单转付到新卡。在途单逐笔核实原主体与渠道状态，未核实前暂停付款。
- 按本手册重新执行授权。运行角色对 `legacy_withdrawals` 只读，对 `withdrawal_evidence`、`refund_resolutions` 仅有查询和新增权限。升级后重跑清点应无结果。用运行角色进行对账并复核差异，再恢复任务。旧版无流水历史的处理中、已支付与已驳回记录依靠迁移标记识别。
- 提现单金额、钱包冻结流水或经办历史出现差异时，暂停普通审核。进入提现审核，按申请编号核实渠道结果，记录渠道查询凭据和说明，禁止填写银行卡号或密钥。归档不改余额、不解除冻结、不确认付款。保留原单、操作历史、凭据快照及经办人，转财务人工核查。不得通过重付、清空原字段或覆盖历史消除差异。
- 支付恢复页的退款归属冲突已停止自动重试。逐笔比对通知订单、实际归属订单、渠道退款流水和原始渠道结果。仅当渠道确认该通知为误报时记录凭据并归档。其余待处理退款继续阻止提现。归档后可查操作者、时间和说明。若归属仍有争议，维持阻断并联系渠道。重新对账，核实平台和相关代理的提现资格。
- 回退前保持停写。新迁移禁止删除审计证据。用备份在隔离环境还原，核对迁移版本、对账结果以及备份后收到的每笔渠道结果。若已出现新业务或凭据，先完成差异保全与补录方案，禁止直接覆盖生产库。

## 20261216_review_controls 升级与交接

1. 停止写入和恢复任务，备份并验证可还原。先按前一节清查缺少核验凭据的银行卡。升级后重新执行本手册的授权，运行角色仅需读取新增的两张表。独立运维角色另外需要对 payout_controls 的 INSERT 和 UPDATE 权限，以及原有账户管理权限。回退需还原已验证备份，禁止直接删除案件关联或历史冻结标记。
2. 复核下列数量和金额，逐笔对照历史凭据和渠道状态。旧数据未记录停用原因，因此升级时已停用、未核验或作用域不符的收款账户关联的在途提现均禁止发起新付款。正常换卡发生在本次升级之后时，原提现仍绑定提交时已核验的账户。

```sql
SELECT w.status, w.account_scope, count(*), sum(w.amount)
FROM withdrawal_destination_holds h JOIN withdrawals w ON w.id=h.withdrawal_id
WHERE w.status IN ('pending','processing')
GROUP BY w.status,w.account_scope;
```

3. 待审单核查后驳回，使用已核验账户重新申请。处理中单据以原提现 ID 查渠道，结果未知时保持冻结，明确成功或失败后据实登记。严禁改绑旧单或再次出款。账本与操作历史不一致时进入补证流程。
4. 在 python_backend 下先运行 `python tools/ops.py account-status --user-id UUID --preview`，查看本人申请与经办数量。将 --preview 换成 `--payouts pause` 可保留登录并暂停新付款，换成 `--payouts resume` 可解除手动暂停。`--active false` 同时停用登录并阻止新付款。恢复登录不会清除手动暂停。运维变更应记录在外部工单中。
5. 对支付或退款跨单冲突，在资金事件中领取核对，比较渠道流水与实际归属订单。经办人失效后由其他有效管理员明确接手。仅确认属于误报时由当前经办人填写核查凭据及说明归档。保留旧表名 refund_resolutions，按 inbox_id 和事件类型区分两类记录。结案后检查其他未处置退款，再运行对账。旧版自动重试任务须同步升级。

## 压测与展示包

在 `python_backend` 下指定数据库名以 `_test` 结尾的隔离 TEST_DATABASE_URL。每次运行使用临时 schema，结束时自动删除。基线与候选版本需使用同一份压测工具、同一数据库配置与相同参数，分开运行。

```bash
python tools/check_capacity.py --orders 200 --concurrency 8
for jobs in 8 16 32
do
  python tools/check_capacity.py --merchant --teams 10 --hot --orders 1000 \
    --concurrency "$jobs" --refund-every 4 --output "/tmp/merchant-$jobs.json"
done
```

默认入口对已支付订单执行分润。`--merchant` 从待支付订单开始，包含合成支付事件持久化和处理，跳过 HTTP、签名与外部渠道。`--hot` 将约八成订单交给一个代理，`--refund-every 4` 对序号为四的倍数的订单发起全额退款。出现非预期支付结果或对账差异时工具以失败退出。

- 吞吐按总订单数除以工作负载总耗时计算，包含退款。结算、退款 P95 分别计算，从任务取得并发名额后开始计时，包含连接等待。跨轮比较使用各轮 P95 的中位数。
- `transactionToConnectionP95Ms` 包括连接获取和预检。`platformLockStatementP95Ms` 统计对平台钱包加行锁的完整语句，包含该语句内的读写。两者都不能当作纯等待时间。
- 结算及退款先在事务内写订单和业务日志，再按平台、代理 UUID 升序处理钱包。禁止在钱包入账前提交事务。回调失败时核对已保存的事件和订单级流水，沿用原事件重试。
- 评估并发度时同时比较吞吐和尾延迟。若吞吐趋平而 P95 继续增长，优先在较低并发度复测。生产参数应根据实际连接池、进程数和支付流量单独确定。

- 在项目根目录按锁文件安装前端依赖，确认提交通过验证，运行 `python scripts/build-showcase-release.py /tmp/folio-release-新版本号`。脚本从 HEAD 提取模板和共享界面，核验同步后使用本机已安装的 Web 依赖构建。输出必须是新目录。发布前检查其中的 release.json、三个角色入口及演示模式。仅发布该目录内容，发布后核对站点 /release.json 与提交号。不要直接发布旧的独立 showcase-site 工作目录。

## 同单多笔退款与历史事件排查

本次变更复用现有收件箱、核查案件、认领和只追加的核查凭据表。已在当前迁移版本的环境无需新增迁移。先更新 Python API 和所有事件处理进程，再更新老板 Web、代理 Web 和两个小程序。旧版客户端仍可使用原有接口。新版原生端需要 `GET /api/agent/activity/cursor` 和 `GET /api/admin/team-network/snapshot` 两个新路由。

### 处理流程

1. 在老板 Web 的资金事件中查找“同单多笔退款”。待认领案件关联最先发现冲突的支付通知。核查该订单的支付流水、所有退款流水和金额，再领取案件。相同渠道交易号的重复通知会归为一组。
2. 只有渠道确认有唯一一笔有效全额退款时，选择该流水。若确认全部为误报，选择“全部为误报，按支付记录结算”。记录渠道凭据和理由并提交。真实多笔退款、部分退款或证据不足时，保留冻结并转渠道人工处理。
3. 如页面提示核查状态变化，刷新后重新核对。服务器在订单锁内复查经办人、待核销事件版本和选择项。凭据、支付重放、分润或冲正、案件结案同事务提交。提交失败时重新查询案件，禁止手动清除冻结字段。
4. 结案后核对付款、退款和分润流水，检查其他待核查订单并再次对账。仍有未决退款时，平台或相关代理的新出款仍可能受限。

### 历史排查

在配置了目标数据库环境变量 `DATABASE_URL` 的后端运维环境运行以下命令。默认只读，输出订单或事件的内部 ID。

```bash
cd python_backend
python tools/refund_recovery.py
```

- `holds` 为没有对应有效冲突案件的冻结订单，可能包括刚收到退款、仍在等待支付的正常短暂状态。先对照渠道和通知时间排除在途事件。
- `duplicates` 为已有同一笔冲正记录、仍停留在未支付错误的等价退款通知。
- `paymentsForReview` 为未产生有效案件且曾因待核查退款失败的支付通知。

先在恢复副本验证。经核实后，使用 `python tools/refund_recovery.py --replay <收件箱事件UUID>` 对后两类候选逐条重放。重放会执行正常处理逻辑，可能记账或生成案件。命令不接受订单 ID，不批量解除拦截。完成后重复只读检查并核对应有的唯一退款和每个通知的处理状态。

### 分页和性能验证

代理流水使用首次读取截止时间、事件时间和唯一 ID 分页，换筛选条件或刷新时从 `cursor=start` 开始。团队列表通过 `rankVersion` 检测成员和次序变化。两个原生端在检测到页间重复或末页数量不符时最多重取一次，持续变动时由用户下拉刷新。

`tools/check_capacity.py` 额外输出平台加锁语句返回至发起事务提交的耗时，以及数据库内每 20 毫秒采样的平台钱包锁等待会话数。使用专用测试库，避免混入其他业务请求。采样可能遗漏短暂等待。加锁语句时长包含执行时间，不能当作纯等待时间。
