const { localizedPage, translate } = require("../../services/locale");
const { syncPrivacy } = require("../../services/privacy");
const { request } = require("../../services/api");
const {
  normalizeAmount,
  validWithdrawalDraft,
  selectDestination,
  matchesWithdrawal,
  validReceipt,
  isMissingWithdrawal,
  withdrawalBlockMessages,
} = require("../../services/withdrawal-recovery");
localizedPage(
  {
    data: {
      hidden: true,
      confirmKey: "",
      editing: false,
      needsSelection: false,
      accounts: [],
      rejectedAccounts: [],
      bankReference: "",
      bankPending: false,
      bankMessage: "",
      bankAwaiting: false,
      activeBank: "",
      pendingBank: "",
      items: [],
      openReceipt: "",
      wallet: null,
      amount: "",
      accountId: "",
      busy: false,
      error: "",
      page: 1,
      failedPage: 0,
      walletFailed: false,
      total: 0,
      loading: false,
      recovering: false,
      recovered: null,
      conflict: false,
      storageFailed: false,
    },
    onShow() {
      syncPrivacy(this);
      this._visible = true;
      this._unloaded = false;
      const ready =
        typeof getApp === "function"
          ? getApp().ready || Promise.resolve()
          : Promise.resolve();
      return ready
        .then(() => {
          if (this._visible === false) return;
          const owner = wx.getStorageSync?.("agent_user_id");
          const key = owner ? `agent_withdrawal_intent:${owner}` : null;
          this.setData({ confirmKey: "" });
          if (this.storageKey && this.storageKey !== key) {
            this.intent = null;
            this._request = (this._request || 0) + 1;
            this.setData({
              loading: false,
              editing: false,
              needsSelection: false,
              hasBank: false,
              accountLabel: "",
              actualAccountHint: "",
              draftAccountHint: "",
              amount: "",
              accountId: "",
              accounts: [],
              rejectedAccounts: [],
              bankReference: "",
              bankPending: false,
              bankMessage: "",
              bankHistoryFailed: false,
              bankAwaiting: false,
              activeBank: "",
              pendingBank: "",
              items: [],
              openReceipt: "",
              wallet: null,
              recovering: false,
              recovered: null,
              conflict: false,
              busy: false,
              page: 1,
              failedPage: 0,
              walletFailed: false,
              total: 0,
            });
          }
          this.storageKey = key;
          let pending;
          try {
            pending = this.storageKey
              ? wx.getStorageSync(this.storageKey)
              : null;
            if (pending && !validWithdrawalDraft(pending))
              throw new Error("Invalid saved withdrawal");
          } catch (_) {
            this.setData({
              storageFailed: true,
              recovering: false,
              amount: "",
              accountLabel: "",
              accountId: "",
              error: "无法读取上次提现申请，请重试。",
            });
            return;
          }
          this.setData({ storageFailed: false });
          if (!pending && this.intent) {
            this.intent = null;
            this.setData({
              recovering: false,
              conflict: false,
              amount: "",
              accountLabel: "",
              accountId: "",
              editing: false,
            });
          }
          if (pending) {
            this.intent = pending;
            this.setData({
              amount: pending.amount,
              accountId: pending.accountId,
              draftAccountHint: pending.accountId.slice(-6),
              recovering: true,
            });
          }
          return Promise.all([this.load(), this.loadBankDecisions()]);
        })
        .catch((error) => {
          if (this._visible !== false) this.setData({ error: error.message });
        });
    },
    onHide() {
      this._visible = false;
      this._request = (this._request || 0) + 1;
      this._bankHistoryVersion = (this._bankHistoryVersion || 0) + 1;
    },
    onUnload() {
      this._unloaded = true;
      this.onHide();
    },
    async load(page = this.data.page) {
      const sequence = (this._request = (this._request || 0) + 1);
      const current = () =>
        sequence === this._request && this._visible !== false;
      this.setData({ loading: true, error: "" });
      const wallet = Promise.all([
        request("/api/agent/payout-accounts"),
        request("/api/agent/withdrawal-eligibility"),
      ])
        .then(([result, eligibility]) => {
          if (!current()) return;
          const accounts = result.items
            .filter((x) => x.verified)
            .map((x) => ({
              ...x,
              displayLabel:
                (x.label || "") +
                " · " +
                translate("编号尾号") +
                " " +
                x.id.slice(-6),
            }));
          const selectedId = selectDestination(
            accounts,
            this.intent?.accountId || this.data.accountId,
            this.data.editing || !!this.intent || !!this.data.amount,
          );
          const selected = accounts.find((x) => x.id === selectedId);
          this.setData({
            accounts,
            activeBank:
              accounts.find((x) => x.provider === "bank")?.label || "",
            pendingBank:
              result.items.find((x) => x.provider === "bank" && !x.verified)
                ?.label || "",
            bankAwaiting: result.items.some(
              (x) => x.provider === "bank" && !x.verified,
            ),
            hasBank: result.items.some((item) => item.provider === "bank"),
            accountId: this.intent?.accountId || selected?.id || "",
            needsSelection:
              !this.intent &&
              !selected &&
              (this.data.editing || !!this.data.amount),
            accountLabel:
              selected?.displayLabel ||
              (this.intent ? "••••" + this.intent.accountId.slice(-6) : ""),
            walletFailed: false,
            wallet: {
              ...eligibility,
              blockMessage: withdrawalBlockMessages?.[eligibility.blockReason],
            },
          });
        })
        .catch(() => {
          if (current()) this.setData({ wallet: null, walletFailed: true });
        });
      const history = request(`/api/agent/withdrawals?page=${page}&pageSize=20`)
        .then((result) => {
          if (!current()) return;
          this.setData({
            page,
            failedPage: 0,
            items: result.items,
            total: result.total,
            openReceipt: result.items.some(
              (item) => item.id === this.data.openReceipt,
            )
              ? this.data.openReceipt
              : "",
          });
        })
        .catch(() => {
          if (current()) this.setData({ failedPage: page });
        });
      await Promise.all([wallet, history]);
      if (current()) this.setData({ loading: false });
    },
    retryLoad() {
      return this.load(this.data.failedPage || this.data.page);
    },
    inputBankReference(event) {
      this.setData({ bankReference: event.detail.value });
    },
    async resubmitBank() {
      if (
        !this.data.wallet ||
        this.data.walletFailed ||
        this.data.loading ||
        this.data.bankAwaiting ||
        this.data.bankPending
      )
        return;
      const reference = this.data.bankReference.trim();
      if (!/^vault_[a-zA-Z0-9_-]{8,100}$/.test(reference)) {
        this.setData({ error: "请输入有效的付款保管凭据。" });
        return;
      }
      const key = this.storageKey;
      this.setData({ bankPending: true, bankMessage: "", error: "" });
      try {
        await request("/api/agent/payout-accounts", {
          method: "POST",
          data: {
            provider: "bank",
            vaultReference: reference,
            label: "银行卡收款",
          },
        });
        if (this.storageKey !== key || this._unloaded) return;
        this.setData({
          bankReference: "",
          bankMessage: "已提交，等待管理员核验支付保管凭据",
        });
        if (this._visible)
          await Promise.all([this.load(), this.loadBankDecisions()]);
      } catch (error) {
        if (this.storageKey === key && !this._unloaded)
          this.setData({ error: error.message });
      } finally {
        if (this.storageKey === key && !this._unloaded)
          this.setData({ bankPending: false });
      }
    },
    bindWechat() {
      request("/api/agent/payout-accounts", {
        method: "POST",
        data: { provider: "wechat" },
      })
        .then(() => this.load())
        .catch((e) => this.setData({ error: e.message }));
    },
    onAmount(e) {
      if (this.intent || this.data.busy) return;
      this.setData({ amount: e.detail.value, editing: true });
    },
    selectAccount(e) {
      if (this.intent || this.data.busy || this.data.loading) return;
      const account = this.data.accounts[Number(e.detail.value)];
      if (account)
        this.setData({
          accountId: account.id,
          accountLabel: account.displayLabel || account.label,
          needsSelection: false,
          editing: true,
        });
    },
    confirmResubmit() {
      return this.submit(true);
    },
    submit(resend = false) {
      if (this.data.busy || this.data.conflict || this.data.storageFailed)
        return;
      if (!this.intent && (this.data.walletFailed || this.data.loading)) return;
      if (!this.intent && this.data.wallet?.blockReason)
        return this.setData({ error: this.data.wallet.blockMessage });
      if (!this.storageKey)
        return this.setData({ error: "请先完成微信登录，再申请提现。" });
      const storageKey = this.storageKey;
      const wasRecovering = this.data.recovering;
      const confirmed =
        resend === true &&
        wasRecovering &&
        this.intent &&
        this.data.confirmKey === this.intent.idempotencyKey;
      this.setData({ confirmKey: "" });
      const current = () => this.storageKey === storageKey && !this._unloaded;
      if (
        !/^\d{1,16}(\.\d{1,2})?$/.test(this.data.amount) ||
        normalizeAmount(this.data.amount) === "0.00" ||
        !this.data.accountId
      )
        return this.setData({ error: "请输入金额并绑定本人收款账户" });
      const pending = this.intent || {
        amount: this.data.amount,
        accountId: this.data.accountId,
        idempotencyKey: `wx-${Date.now()}-${Math.random().toString(36).slice(2)}`,
      };
      try {
        const stored = wx.getStorageSync(storageKey);
        if (
          stored &&
          (!validWithdrawalDraft(stored) ||
            stored.idempotencyKey !== pending.idempotencyKey ||
            !matchesWithdrawal(pending, stored))
        )
          return this.onShow();
        if (!stored) wx.setStorageSync(storageKey, pending);
      } catch (_) {
        this.setData({
          error: "无法保存提现申请，本次请求尚未发送。请释放存储空间后重试。",
        });
        return;
      }
      this.intent = pending;
      this.setData({ busy: true, error: "", recovered: null, conflict: false });
      let submitted = false;
      let confirmedMissing = false;
      const lookup = this.data.recovering
        ? request(
            `/api/agent/withdrawal-intents?key=${encodeURIComponent(pending.idempotencyKey)}`,
          ).catch((e) => {
            if (isMissingWithdrawal(e.statusCode, e.data?.code)) {
              confirmedMissing = true;
              return null;
            }
            throw e;
          })
        : Promise.resolve(null);
      return lookup
        .then((found) => {
          if (found) return found;
          if (!current()) return null;
          if (wasRecovering && confirmedMissing) {
            if (
              this.data.loading ||
              this.data.walletFailed ||
              !this.data.wallet
            )
              throw new Error();
            if (!this.data.accounts.some((x) => x.id === pending.accountId)) {
              if (!this.clearSavedIntent(storageKey, pending)) return null;
              this.intent = null;
              this.setData({
                recovering: false,
                editing: true,
                needsSelection: true,
                amount: "",
                accountId: "",
                accountLabel: "",
                error: "未查到原申请，原账户已不可用。请重新选择收款账户。",
              });
              return null;
            }
            if (this.data.wallet.blockReason) {
              this.setData({ error: this.data.wallet.blockMessage });
              return null;
            }
            if (!confirmed) {
              this.setData({
                confirmKey: pending.idempotencyKey,
                error: "未查到原申请。请核对金额与账户，确认后才能重新提交。",
              });
              return null;
            }
          }
          if (wasRecovering && (!confirmedMissing || !confirmed))
            throw new Error();
          submitted = true;
          return request("/api/agent/withdrawals", {
            method: "POST",
            data: pending,
          });
        })
        .then((result) => {
          if (result === null && !submitted) return;
          if (
            !validReceipt(result, "agent", storageKey.split(":")[1]) ||
            (!submitted && !result.accountId) ||
            (submitted &&
              (normalizeAmount(result.amount) !==
                normalizeAmount(pending.amount) ||
                ("accountId" in result && !matchesWithdrawal(pending, result))))
          )
            throw new Error("Invalid receipt");
          if (!submitted && !matchesWithdrawal(pending, result)) {
            if (current())
              this.setData({
                recovered: result,
                conflict: true,
                draftAccountHint: this.accountHint(pending.accountId),
                actualAccountHint: this.accountHint(result.accountId),
              });
            return;
          }
          if (!current()) return;
          this.setData({ recovered: result });
          if (!this.clearSavedIntent(storageKey, pending)) return;
          this.intent = null;
          this.setData({
            amount: "",
            recovering: false,
            recovered: result,
            editing: false,
          });
          if (this._visible !== false) {
            return this.load();
          }
        })
        .catch((e) => {
          if (
            submitted &&
            e.statusCode >= 400 &&
            e.statusCode < 500 &&
            (!wasRecovering || confirmedMissing) &&
            ![401, 403, 408, 429].includes(e.statusCode) &&
            e.data?.code !== "IDEMPOTENCY_CONFLICT"
          ) {
            if (!current()) return;
            if (!this.clearSavedIntent(storageKey, pending)) return;
            this.intent = null;
            this.setData({ recovering: false, error: e.message });
          } else if (current())
            this.setData({
              recovering: true,
              error: "申请结果尚未确认，请核对上次结果，确认前不能新建申请。",
            });
        })
        .finally(() => {
          if (current()) this.setData({ busy: false });
        });
    },
    accountHint(id) {
      if (!id) return "—";
      const account = this.data.accounts.find((item) => item.id === id);
      return [account?.label, "••••" + id.slice(-6)]
        .filter(Boolean)
        .join(" · ");
    },
    clearSavedIntent(key, intent) {
      try {
        if (wx.getStorageSync(key)?.idempotencyKey === intent.idempotencyKey)
          wx.removeStorageSync(key);
        return true;
      } catch (_) {
        this.setData({
          recovering: true,
          error: "无法清理本地申请记录，请重试核对。",
        });
        return false;
      }
    },
    resolveConflict() {
      if (!this.data.conflict || !this.intent || !this.storageKey) return;
      const { storageKey, intent } = this;
      wx.showModal({
        title: translate("申请内容冲突"),
        content: translate("已核对原申请后，可清除这份本地草稿。"),
        confirmText: translate("清除草稿"),
        cancelText: translate("返回"),
        success: ({ confirm }) => {
          if (
            !confirm ||
            storageKey !== this.storageKey ||
            intent !== this.intent
          )
            return;
          if (!this.clearSavedIntent(storageKey, intent)) return;
          this.intent = null;
          this.setData({
            amount: "",
            accountId: "",
            accountLabel: "",
            conflict: false,
            recovering: false,
          });
          this.load();
        },
      });
    },
    loadBankDecisions() {
      const key = this.storageKey;
      const version = (this._bankHistoryVersion =
        (this._bankHistoryVersion || 0) + 1);
      const current = () =>
        this._bankHistoryVersion === version &&
        this.storageKey === key &&
        this._visible !== false;
      return request("/api/agent/payout-accounts/decisions")
        .then(({ items }) => {
          if (!current()) return;
          this.setData({
            rejectedAccounts: items,
            bankHistoryFailed: false,
          });
        })
        .catch((error) => {
          if (!current()) return;
          const denied = [401, 403].includes(error.statusCode);
          this.setData({
            bankHistoryFailed: !denied,
            ...(denied ? { rejectedAccounts: [] } : {}),
          });
        });
    },
    async receive(event) {
      if (this.data.confirming) return;
      this.setData({ confirming: true, error: "" });
      try {
        const info = await request(
          `/api/agent/withdrawals/${event.currentTarget.dataset.id}/transfer`,
        );
        if (
          !info.package ||
          info.state !== "waiting" ||
          !wx.requestMerchantTransfer
        )
          throw new Error();
        await new Promise((resolve, reject) =>
          wx.requestMerchantTransfer({
            mchId: info.mchId,
            appId: info.appId,
            package: info.package,
            success: resolve,
            fail: reject,
          }),
        );
        this.onShow();
      } catch {
        this.setData({ error: "暂无可确认的转账，请核对提现状态。" });
      } finally {
        this.setData({ confirming: false });
      }
    },
    toggleReceipt(event) {
      const { id } = event.currentTarget.dataset;
      this.setData({ openReceipt: this.data.openReceipt === id ? "" : id });
    },
    previous() {
      if (this.data.page <= 1) return;
      return this.load(this.data.page - 1);
    },
    next() {
      if (this.data.page * 20 >= this.data.total) return;
      return this.load(this.data.page + 1);
    },
  },
  "收款与提现",
);
