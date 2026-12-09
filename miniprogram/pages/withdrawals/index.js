const { localizedPage, translate } = require("../../services/locale");
const { syncPrivacy } = require("../../services/privacy");
const { request } = require("../../services/api");
const {
  normalizeAmount,
  matchesWithdrawal,
  isMissingWithdrawal,
  withdrawalBlockMessages,
} = require("../../services/withdrawal-recovery");
localizedPage(
  {
    data: {
      hidden: true,
      accounts: [],
      rejectedAccounts: [],
      bankReference: "",
      bankPending: false,
      bankMessage: "",
      canResubmitBank: false,
      items: [],
      openReceipt: "",
      wallet: null,
      amount: "",
      accountId: "",
      busy: false,
      error: "",
      page: 1,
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
          if (this.storageKey && this.storageKey !== key) {
            this.intent = null;
            this.setData({
              amount: "",
              accountId: "",
              accounts: [],
              rejectedAccounts: [],
              bankReference: "",
              bankPending: false,
              bankMessage: "",
              bankHistoryFailed: false,
              canResubmitBank: false,
              items: [],
              openReceipt: "",
              wallet: null,
              recovering: false,
              recovered: null,
              conflict: false,
              busy: false,
              page: 1,
              total: 0,
            });
          }
          this.storageKey = key;
          let pending;
          try {
            pending = this.storageKey
              ? wx.getStorageSync(this.storageKey)
              : null;
            if (pending && typeof pending.idempotencyKey !== "string")
              throw new Error("Invalid saved withdrawal");
          } catch (_) {
            this.setData({
              storageFailed: true,
              error: "无法读取上次提现申请，请重试。",
            });
            return;
          }
          this.setData({ storageFailed: false });
          if (pending && typeof pending.idempotencyKey === "string") {
            this.intent = pending;
            this.setData({
              amount: pending.amount,
              accountId: pending.accountId,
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
    load() {
      const sequence = (this._request = (this._request || 0) + 1);
      const page = this.data.page;
      this.setData({ loading: true });
      return Promise.all([
        request("/api/agent/payout-accounts"),
        request("/api/agent/withdrawal-eligibility"),
        request(`/api/agent/withdrawals?page=${page}&pageSize=20`),
      ])
        .then(([a, w, r]) => {
          if (sequence !== this._request || this._visible === false) return;
          const accounts = a.items.filter((account) => account.verified);
          const selected =
            accounts.find((account) => account.id === this.data.accountId) ||
            (this.intent ? null : accounts[0]);
          this.setData({
            accounts,
            accountId: this.intent?.accountId || selected?.id || "",
            accountLabel: selected?.label || "",
            wallet: {
              ...w,
              blockMessage: withdrawalBlockMessages?.[w.blockReason],
            },
            openReceipt: r.items.some(
              (item) => item.id === this.data.openReceipt,
            )
              ? this.data.openReceipt
              : "",
            items: r.items,
            total: r.total,
            error: "",
          });
        })
        .catch((e) => {
          if (sequence === this._request && this._visible !== false)
            this.setData({ error: e.message });
        })
        .finally(() => {
          if (sequence === this._request && this._visible !== false)
            this.setData({ loading: false });
        });
    },
    inputBankReference(event) {
      this.setData({ bankReference: event.detail.value });
    },
    async resubmitBank() {
      if (!this.data.canResubmitBank || this.data.bankPending) return;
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
      if (this.intent) return;
      this.setData({ amount: e.detail.value });
    },
    selectAccount(e) {
      if (this.intent) return;
      const account = this.data.accounts[Number(e.detail.value)];
      if (account)
        this.setData({ accountId: account.id, accountLabel: account.label });
    },
    submit() {
      if (this.data.busy || this.data.conflict || this.data.storageFailed)
        return;
      if (!this.intent && this.data.wallet?.blockReason)
        return this.setData({ error: this.data.wallet.blockMessage });
      if (!this.storageKey)
        return this.setData({ error: "请先完成微信登录，再申请提现。" });
      const storageKey = this.storageKey;
      const wasRecovering = this.data.recovering;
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
        wx.setStorageSync(storageKey, pending);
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
          submitted = true;
          return request("/api/agent/withdrawals", {
            method: "POST",
            data: pending,
          });
        })
        .then((result) => {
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
          this.setData({ amount: "", recovering: false, recovered: result });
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
            canResubmitBank: items.some((item) => item.provider === "bank"),
            bankHistoryFailed: false,
          });
        })
        .catch((error) => {
          if (!current()) return;
          const denied = [401, 403].includes(error.statusCode);
          this.setData({
            bankHistoryFailed: !denied,
            ...(denied ? { rejectedAccounts: [], canResubmitBank: false } : {}),
          });
        });
    },
    toggleReceipt(event) {
      const { id } = event.currentTarget.dataset;
      this.setData({ openReceipt: this.data.openReceipt === id ? "" : id });
    },
    previous() {
      if (this.data.page <= 1) return;
      this.setData({ page: this.data.page - 1 });
      this.load();
    },
    next() {
      if (this.data.page * 20 >= this.data.total) return;
      this.setData({ page: this.data.page + 1 });
      this.load();
    },
  },
  "收款与提现",
);
