# 生产资金与恢复验收

新版生产环境必须先按[商户隔离与上线验收](tenants.md)准备每个租户。下文以已有单项目 commission 为例，须设置 TENANT_ID=commission 和 API_ORIGIN。多项目时使用独立配置及带租户名的定时器。

适用于 Linux、systemd、Docker Compose v2.24+、Python 3.12 和本项目自带的 PostgreSQL 16。部署前先阅读[迁移与恢复手册](runbook.md)。以下路径按单台宿主机编写。首次切换前登记发布提交、负责人、商户号、可接受的数据丢失时间、恢复时限和回退版本。

## 1. 发布前检查

1. 校验发布包，将版本目录链接到 `/opt/folio/current`。保留上一版本目录。使用原项目名和数据卷。将 `.env.example` 复制至 `/etc/folio/production.env`，设为 600。按[管理员动态码指引](commerce.md)配置 `ADMIN_MFA_JSON`，设置 `APP_ENV=production`，填写真实 HTTPS 的 WEB_ORIGIN（无路径和结尾斜线）和推广地址。生产密钥独立随机生成，按角色使用不同的微信应用和 JWT 受众。
2. 运行与迁移使用独立 PostgreSQL 账户、独立密码，同一 `database:5432/commission`。备份针对内置数据库。外置数据库需使用相应的备份与监控方案，不能套用本脚本。API、Web 仅允许通过回环端口接入，数据库不开放宿主端口。worker 仅接收数据库地址和健康目录。
3. 按下一节选一个收款入口。发布前执行配置检查，避免直接打印解析后的 Compose 配置，其中含密钥。发布包检查实际镜像引用与发布摘要一致。镜像内 API 启动时再次校验密钥和渠道配置。

```bash
cd /opt/folio/current
unset BACKEND_IMAGE WEB_IMAGE
opts=(-p commission --env-file /etc/folio/production.env --env-file release-images.env)
# 仅微信支付直连时追加这行
opts+=(-f compose.wechatpay.yaml)
python3 scripts/ops/preflight.py -f compose.yaml "${opts[@]}"
dc() { docker compose -f compose.yaml "${opts[@]}" "$@"; }
```

沿用运行手册拉取镜像、备份、停写、迁移、授权及启动步骤。上面的 dc 函数与 opts 保留到最后，基础 compose.yaml 必须在覆盖文件之前。启动命令为 `bash scripts/start-stack.sh "${opts[@]}"`。上线前在公网入口核对证书、主机名、真实 HTTPS Origin、代理转发及请求体大小。仅公开业务路径，拒绝对外访问调试文档、健康探针和数据库。入口使用受信任代理、请求速率限制和日志脱敏。启用时间同步。

## 2. 商户通知与异常处理

**可信网关**使用原 `POST /api/payments/webhook` 与 PAYMENT_WEBHOOK_SECRET。网关负责原生渠道校验。移除微信支付覆盖文件。

**微信支付直连商户**使用 `POST /api/payments/wechat/notify`。支付与退款都配置为 API 域名下的这个 HTTPS 地址，原样传递请求体与 Wechatpay-* 头。清空 PAYMENT_WEBHOOK_SECRET。在 production.env 设置 `WECHAT_PAY_CONFIG_PATH=/etc/folio/wechat-pay.json`。只把该文件只读挂载给 API。按容器 app 用户实际 UID/GID 设置读取权限，禁止其他用户读取。严禁上传仓库、放进 Web 或小程序。

```json
{
  "tenant_id": "commission",
  "merchant_id": "<直连商户号>",
  "app_id": "<收款小程序 AppID>",
  "api_v3_key": "<32 字节 API v3 密钥>",
  "public_key_id": "PUB_KEY_ID_<数字>",
  "public_key_pem": "<带换行转义的微信支付 RSA 公钥 PEM>"
}
```

- 使用微信支付公钥模式。启动时加载一个公钥 ID。按[官方验签规则](https://pay.wechatpay.cn/doc/v3/merchant/4013053249)核对来源。轮换时先在预发布验证，协调切换并重建 API，核查切换窗口内的失败通知。
- 先创建本地订单，再由商户收银系统发起支付。`out_trade_no` 与本地 order_no 必须相同，最长 32 位。通知按[支付成功](https://pay.wechatpay.cn/doc/v3/merchant/4012791902)和[退款结果](https://pay.wechatpay.cn/doc/v3/merchant/4012791906)映射，限人民币，金额以整数分解析。退款按 refund_id 去重，同时核对原 transaction_id。退款先到时先保存事件和阻断出款，再应答 204。匹配支付到达后同事务冲正。
- 仅支持全额支付与全额退款。已验签且匹配订单总额的部分退款会留下待处置记录和付款保护，不会自动按全额冲正。非成功状态、错误签名、未知订单、金额不符或异常退款需查商户订单和渠道凭据。验签或业务校验前被拒的通知可能尚未入库，不能只依赖 inbox 重试。保持争议款项停付，联系渠道核验并由财务复核。不得修改流水、清除冻结或补造支付成功通知。
- 每日按商户渠道账单比对订单号、支付交易号、退款交易号、总额和状态。核对跨日冲正、异常通知与丢失回调。已收款而平台无记录时先查单再申请渠道重发。[商户运营手册](commerce.md)说明如何启用收银台、下载并比对交易账单、开通双人复核及微信转账。退款发起仍由商户处理。
- 正式接入需在商户环境验证小额收款、分润、退款和账单。重复、乱序和异常场景用隔离环境。切换旧网关前核对未结清订单的原 provider 与交易号，避免历史退款引用被误判为新渠道。

## 3. 备份、恢复与告警

将以下设置保存到 `/etc/folio/operations.env`，权限 600。将项目名换成实际值。走可信网关时 COMPOSE_FILE 只保留 compose.yaml。ALERT_WEBHOOK_URL 只填已批准接收告警的 HTTPS JSON 接口，留空时仅输出结构化日志。

```dotenv
COMPOSE_PROJECT_NAME=commission
COMPOSE_FILE=compose.yaml:compose.wechatpay.yaml
COMPOSE_ENV_FILES=/etc/folio/production.env,/opt/folio/current/release-images.env
FOLIO_STATE_DIR=/var/lib/folio
FOLIO_DISK_PATH=/var/lib/docker
RESTIC_ENV_FILE=/etc/folio/restic.env
ALERT_WEBHOOK_URL=
```

在 `/etc/folio/restic.env` 写入专用异地备份仓库，例如下列 S3 兼容配置。使用 Docker env-file 格式，每行一个实际值，无外层引号。权限 600。备份口令由独立保管人异地保存。检查存储端权限、版本保护、加密、空间和保留期。生产禁止设置 FOLIO_TEST_VOLUME。

```dotenv
RESTIC_REPOSITORY=s3:https://<对象存储域名>/<桶>/<独立目录>
RESTIC_PASSWORD=<独立随机口令>
AWS_ACCESS_KEY_ID=<专用访问标识>
AWS_SECRET_ACCESS_KEY=<专用密钥>
```

由宿主机管理员执行，确保 /opt/folio/current 及安装脚本仅管理员可写。Docker 管理权限只交给受信任的运维账户。首次仅对空新仓库运行 init。使用已有仓库时跳过 init。每一步确认成功后再继续。

```bash
cd /opt/folio/current
install -m 0644 scripts/ops/systemd/* /etc/systemd/system/
systemctl daemon-reload
systemctl start folio@init.service
systemctl start folio@backup.service
systemctl start folio@restore-check.service
systemctl start folio@monitor.service
systemctl enable --now folio-backup.timer folio-restore-check.timer folio-monitor.timer
systemctl list-timers 'folio-*'
journalctl -u folio@restore-check.service -u folio@monitor.service -n 30
```

默认每天 UTC 02:00 将 [pg_dump](https://www.postgresql.org/docs/16/app-pgdump.html) 自定义归档经管道送入 [restic](https://restic.readthedocs.io/en/stable/040_backup.html)。只有两端都成功才标为 complete。每周日 UTC 05:00 从本项目最后一份 complete 快照在内部 Docker 网络临时建库，通过 [pg_restore](https://www.postgresql.org/docs/16/app-pgrestore.html)、迁移结构检查与只读对账后清理。演练使用真实备份时须保证宿主机磁盘加密、可用空间、日志访问和隔离策略满足数据要求。恢复过程中未写入线上库。异常中断后复查是否有遗留 folio-verify 容器和卷。

- 快照保留与清理由运维按批准的保留策略单独执行。每日逻辑备份不提供连续恢复。更短的恢复点目标需要 WAL 归档及 PITR 演练。单独保管数据库角色、授权脚本、密钥和发布版本。灾难恢复时先停写，保全增量和渠道凭据，恢复至新库，重新授权，核对每笔在途资金，双人复核后切换。
- 每分钟采集主机负载、内存、磁盘、容器、数据库连接与锁等待、worker、近五分钟 API 错误和资金异常。监控阈值包括磁盘 85%、内存 90%、五分钟负载每核 1.5、连接 85%、备份 26 小时、演练 8 天。待处理支付和冻结订单超过五分钟、提现处理中超过半小时、对账差异或失败回调需核查。HTTP 错误来自最近两万条 API 日志，另配入口层日志监控。
- 输出只含项目名、状态、时间、告警名与聚合指标。异常变化立即通知，相同异常 30 分钟提醒，恢复发送 recovered。投递失败下一轮重试。命令退出码 0 表示正常，1 表示当前有告警，2 表示执行失败。独立外部监控应检测整机失联、定时器停止、实际通知投递、外部 HTTPS 可用性和证书到期。
- 发布前在测试主机验证告警接收、恢复通知及值班响应。对需调节的 CPU、连接、队列和恢复阈值按实际压测与值班要求评估。禁止把测试机 TPS 直接当作生产承诺。

## 4. 可重复验收

`CHECK_OPERATIONS=1 bash scripts/check-stack.sh` 在新建的临时 Compose 项目测试真实 HTTP 网关签名、重复通知、三方余额、加密备份、隔离恢复和告警恢复。使用合成数据与临时本地卷，强制关闭外部通知。微信直连验签另由 pytest 使用本地密钥和合成报文覆盖。CI 保留 synthetic-capacity 报告 14 天。记录正式商户验收、异地存储恢复、实际告警送达和外部入口检查后，再批准开放流量。
