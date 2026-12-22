# 商户隔离与上线验收

## 数据边界

同一代码版本可以部署给多家商户。每个商户独占一个 Compose 项目、PostgreSQL 实例和卷、应用网络、Web、API、worker、微信应用、商户凭据及备份仓库。管理员只能查看本项目。单个项目的订单、推广码、平台钱包和付款流水仍使用原有结构。不要在一个库里混放多个商户的历史数据。部署前确认宿主机容量和备份窗口，宿主机及 Docker 管理权限仍属于受信任运维边界。

TENANT_ID 等于永久 Compose 项目名，允许 2 至 48 位小写字母、数字、连字符，以字母开头。租户由部署配置决定。浏览器不能通过查询参数、Cookie 或请求头切换数据库。Web 保留 Host，服务端代理携带内部租户标识并检查响应。API 只接受本商户公网域名或本网络内的服务地址。会话和收银台签名票据带有租户声明。升级后安排全部用户重新登录并重发未用付款单。隔离原则参考 [OWASP 多租户指南](https://cheatsheetseries.owasp.org/cheatsheets/Multi_Tenant_Security_Cheat_Sheet.html) 和 [Compose 项目命名](https://docs.docker.com/compose/how-tos/project-name/)。

## 新商户

在受限 Linux 部署主机校验版本包和 SHA256SUMS，使用保留 REVISION 和 release-images.env 的解压目录。下文示例在 /opt/folio/current 执行，域名和端口替换为实际值。全程保持外部交易入口停写。禁止把生产环境文件放入源码目录。

```bash
umask 077
python3 scripts/ops/fleet.py init shop-a --web portal.a.example --api api.a.example --web-port 3101 --api-port 3100
tenant=shop-a
dir=/etc/folio/tenants/$tenant
opts=(-p "$tenant" --env-file "$dir/production.env" --env-file release-images.env)
dc() { docker compose -f compose.yaml "${opts[@]}" "$@"; }
```

初始化创建私有目录和独立随机密钥，不覆盖已有目录。先在 production.env 配置两套真实微信应用 ID 和密钥。默认生成独立网关签名密钥，须受控同步给该商户网关。使用微信直连时，按[支付配置](production.md)清空网关密钥，填入 WECHAT_PAY_CONFIG_PATH，把文件放在本租户目录的 wechat-pay.json，权限 600，确保容器 app 用户能读。tenant_id、app_id、notify_url 分别匹配项目、代理应用和 API_ORIGIN 下的回调。将 operations.env 的 COMPOSE_FILE 设为 compose.yaml:compose.wechatpay.yaml，并在上述 opts 追加 `opts+=(-f compose.wechatpay.yaml)`。首次验证期间勿开启自动出款。开启后 API 启动会继续处理历史队列。

```bash
dc pull
dc up -d --wait database
dc run --rm --no-deps migrate
dc run --rm --no-deps migrate python tools/migrate.py check
dc exec database psql -X -U postgres -d commission
```

新库首次升级自动绑定。在上面的 psql 会话创建受限角色，使用交互口令提示输入本商户 COMPOSE_DATABASE_URL 中的随机口令。已有角色先核实权限及归属，不要重新创建。

```sql
CREATE ROLE commission_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
\password commission_app
\q
```

```bash
dc exec -T database psql -X -v ON_ERROR_STOP=1 -U postgres -d commission <scripts/runtime-grants.sql
dc run --rm --no-deps api python tools/ops.py bootstrap-admin --username owner
dc run --rm --no-deps api python tools/ops.py bootstrap-admin --username reviewer
dc run --rm --no-deps api python tools/ops.py bootstrap-admin --username cashier
```

按[商户运营手册](commerce.md)给每个在职管理员绑定独立动态码，并用命令输出的 UUID 配置 ADMIN_MFA_JSON。启动最低两人，正式上线检查要求至少三人且所有在职管理员都可登录，便于平台提现岗位分离。配置 restic.env 的专属异地仓库和访问凭据、operations.env 的 HTTPS 告警地址。所有环境文件只给部署账户读，避免输出解析后的 Compose 配置。

## 已有商户升级

1. **不可运行新租户初始化来覆盖原配置。** 确认原项目名、原卷、数据库、管理员、商户号和流水实际归属。保留原密码和备份。先用原版本停写、完成加密备份和隔离恢复，停止旧 API 与 worker，保留数据库。旧项目名不符合新规则时，在隔离实例按经核实的归属恢复后升级，不要通过改名误建空库。
2. 复制原有配置到本租户私有目录，沿用原项目名和端口，设置 TENANT_ID、API_ORIGIN、WEB_ORIGIN、APP_ENV=production。operations.env 参考下方。原始 Prisma 库先用上一版本完成基线接管。已经混合多商户的库须单独拆分并逐户对账，本工具不会推断归属。
3. 确认当前 dc 指向正确项目。在核验后的已有单商户库，执行 `dc run --rm --no-deps migrate python tools/migrate.py bind-tenant --confirm-tenant "$tenant"`。迁移、标记与结构核验在同一事务完成。未确认的存量库和已绑定其他商户的库均拒绝升级。重跑 check、授权并补齐 MFA。日常升级使用普通 upgrade。
4. 切换前复核付款意图、待查单、冻结、在途转账、上个版本的差异工单和完整资金对账。不要通过修改标记、删除卷或降级到不检查租户的旧 API 来处理归属错误。

## 路由和小程序

- 每个 HTTPS 主机仅路由到对应回环端口。反向代理保留实际 Host、Origin、原始回调体和微信签名头，拒绝未知主机和来自浏览器的租户选择头。不要用客户端提供的转发头选择租户。API 允许微信应用携带 X-Folio-Tenant 进行一致性检查。Web 和 API 禁止公网访问 /health/、/docs、/redoc、/openapi.json，禁止缓存账户和资金接口。保持 X-Folio-Tenant 响应头用于验证。先只允许验收人员及验证主机访问。
- 在每个商户单独的源码工作副本运行 `python3 scripts/configure-miniprogram.py --registry tenants.json --tenant-id shop-a --agent-appid "$AGENT_APP_ID" --admin-appid "$ADMIN_APP_ID" --api-url https://api.a.example --web-url https://portal.a.example`。检查两个工程的 project.config.json 和 config.js，核实微信业务域名和请求域名。运行 `python3 scripts/ops/fleet.py app-registry > tenants.json`，向构建环境传送该仅含应用标识及域名的文件。手动 CI 编译需设置 FOLIO_TENANT_REGISTRY 为该文件的 JSON 内容，并设置 FOLIO_TENANT_ID、FOLIO_API_ORIGIN、FOLIO_WEB_ORIGIN 及配套微信 CI 变量和密钥。禁止把商户私钥交给前端。
- 保留绑定配置的租户清单，目录内只放完整租户项目。运行 `python3 scripts/ops/fleet.py check` 比对所有项目的身份、主机、端口、两套应用、商户密钥、管理员种子、数据库口令及备份仓库。检查覆盖该目录登记的项目，多主机时需统一盘点，确保目录外无重复配置。

## 上线前最后检查

示例 operations.env 使用纯 KEY=value 格式，告警 URL 中的特殊字符应正确编码。既有商户同步修改路径。默认定时任务读取 /etc/folio/tenants/项目名/operations.env。

```dotenv
COMPOSE_PROJECT_NAME=shop-a
COMPOSE_FILE=compose.yaml
COMPOSE_ENV_FILES=/etc/folio/tenants/shop-a/production.env,/opt/folio/current/release-images.env
FOLIO_TENANT_ROOT=/etc/folio/tenants
FOLIO_STATE_DIR=/var/lib/folio
RESTIC_ENV_FILE=/etc/folio/tenants/shop-a/restic.env
ALERT_WEBHOOK_URL=https://alerts.example/folio
```

```bash
python3 scripts/ops/fleet.py check
bash scripts/start-stack.sh "${opts[@]}"
install -m 644 scripts/ops/systemd/folio-*@.* /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now "folio-monitor@$tenant.timer" "folio-backup@$tenant.timer" "folio-restore-check@$tenant.timer"
ops() {
  systemd-run --quiet --wait --pipe --collect --working-directory=/opt/folio/current \
    --property="EnvironmentFile=$dir/operations.env" --property=UMask=0077 \
    /usr/bin/python3 scripts/ops/manage.py "$1"
}
# 仅首次创建空的独立备份仓库时运行 init
ops init
ops backup
ops restore-check
ops monitor
ops readiness
```

勿同时启用旧版单实例定时器与同一项目模板。首次启用前确认私有备份存储的加密、保留、权限和可恢复性。监控约每分钟执行，备份每天，隔离恢复每周。上线检查必须对最新完整快照重新演练。验收命令核对版本包镜像摘要、运行实例、环境变量、租户归属、数据库权限、实际管理员、对账差异、告警、备份及公网 HTTPS 响应。失败会返回非零，排除错误后重跑。成功记录写入本租户状态目录的 readiness，包含提交号、快照与时间，只代表当时检查通过。

**人工放量条件**包括已核验两套真机登录和域名、支付成功及取消、通知重发、日账单、真实小额收款与转账、告警送达、独立人员复核和恢复时限。按风险逐步放量，不能把脚本成功作为实付授权。若出现串户迹象、差账或未知转账，立即停该租户入口和新出款，保留审计证据并核实渠道。恢复时只把经验证的本租户快照还原到新的隔离卷，先查清快照后已发生的付款和退款，防止重复转账。旧版本必须兼容租户检查和当前库结构，否则保留停写并前向修复。退租先停任务、撤销身份与凭据，按保留策略封存本租户备份，不自动销毁数据。

## 第四阶段升级与放行

数据库版本 `20261225_phase5`。先停止旧版 API 和出款进程，保留加密快照、原始回执、商户凭据版本和旧版工具。用原版本完成恢复演练。确认历史转账全部有初审、认领和渠道证据。执行前述迁移与结构检查，**重新执行 scripts/runtime-grants.sql**，再启动实例。旧自动任务中尚未发出的记录将进入重新审批。禁止回退到绕过派发检查的旧进程。

### 备份仓库

- 首次使用空仓库执行 `ops init`。它会在受限状态目录保存 repository.json，其中包含本商户 ID、仓库 ID 和目标摘要。每台主机使用统一的 FOLIO_STATE_DIR，独立备份这个目录。不要复制其他商户的状态文件。
- 旧仓库升级或更换主机时，先从原有运维记录和仓库管理员独立核对 64 位仓库 ID、存储目标及租户。用受限运维环境临时设置 `CONFIRM_REPOSITORY=shop-a/已核对的完整仓库ID`，运行 `ops enroll`，然后移除该配置。定时器不会自动登记。已有绑定不可覆盖。先登记再启用定时任务。
- 每次备份、恢复演练和上线检查重新核对身份。绑定不符时停止该租户任务并调查配置漂移。禁止删掉绑定重试。跨主机须集中核对商户清单和仓库 ID，单台机器无法发现其他机器上未登记的重复项。

### 自动出款

1. API 每次生产启动都会关闭该库所有副本的新转账派发，更新启动批次。维护和恢复前先在老板 Web 资金工作台的「操作审计与微信对账」点击「紧急停付」，确认已停止新增派发。已保留派发权的请求可能仍在途，必须查原单。此按钮只控制系统的微信自动转账，人工转账另行停办。
2. 轮换密钥一律重建容器。保留原商户查询能力，先查清旧商户所有未结交易。只去掉 transfer 可暂停新发并保留主动查单所需的签名配置。不能删除全部直连配置。monitor 每分钟核对镜像、环境、商户文件挂载与启动摘要。五分钟没有有效心跳即不再允许新派发。检查主机时间、定时器和独立告警通道。
3. 复核快照后发生的订单、退款和转账。运行 `ops backup`、`ops restore-check`、`ops monitor`、`ops readiness`。重复验收会清除先前放行。仅在全部通过且财务验收完成后，由两名不同在职管理员分别在资金工作台查看版本并审批放行。未配置自动转账的商户无需放行。停付后须重新验收。监控心跳中断期间仍应人工检查原单。
4. 原审批人失效或启动批次变化后，未发送任务进入 REAPPROVAL_REQUIRED。核查渠道和审批历史，确认从未派发才可在提现详情重新双审。接任人必须区别于原认领人及本次初审人。已发送、未知、已有回执的任务一律禁止走这条路径。原始证据保留。不要通过 SQL 修改余额或删除任务。
5. 对账工单中出现 transfer evidence mismatch 时，对照初审、接任记录、商户、提现状态、渠道回执和冻结流水逐项核实。恢复前应确保对账重新通过。账单页按北京时间选择日期，支持刷新渠道数据、打开最近报告、翻页、认领、独立复核。历史通知缺少渠道时间时保留本地入账时间，时间差异人工核验，报告操作不调整钱包。

### 发布和验收范围

微信候选包必须配置租户 ID、两套独立 AppID 和正式 HTTPS 域名。构建前对照商户登记清单。入口代理须透传 X-Folio-Tenant，两个小程序和游客付款页都会校验。管理员过期后重新输入动态码，禁止静默重放审批。生产开放仍需两套真机测试、商户实付授权、实际渠道对账、恢复时限和告警送达记录。CI 使用一次性 TLS 证书与模拟渠道，禁止将测试证据当作实付授权。

### 第五阶段出款与复核

- 升级前暂停出款、停止旧版本并验证备份。迁移会撤销旧放行。每次执行 `ops readiness` 都会先轮换审批批次，失败后保持暂停。监控发现备份或恢复失败、运行配置漂移时撤销授权。监控中断超过五分钟后需重新验收。
- 紧急停付可在资金工作台直接操作，也可在对应租户的部署环境执行 `python3 scripts/ops/manage.py pause`。核对数据库中 payout_gate 的 revision 和 heartbeat 均已清空。如数据库不可达，立即停掉出款进程，恢复后再次停付并核对。已预留或已发往渠道的转账仍需查单，禁止重新发起。
- 两名管理员核对版本与快照后须在初审后 15 分钟内完成复核。过期时重新验收。未发送的旧批次转账需两名管理员重新审批，首人审批超时或批次变化后重新计次。
- 账单历史按商户、应用、账单日筛选。新报告按渠道流水、订单、日期、差异原因与金额关联处理记录。旧报告缺少渠道流水及金额快照，保留原报告内的处理记录，不自动合并。
