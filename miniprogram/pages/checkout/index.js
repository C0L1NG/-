const matchesTenant = (headers = {}) =>
  !TENANT_ID ||
  Object.entries(headers)
    .filter(([name]) => name.toLowerCase() === "x-folio-tenant")
    .map(([, value]) => value)
    .join(",") === TENANT_ID;
const { localizedPage } = require("../../services/locale");
const { request } = require("../../services/api");
const { API_BASE_URL, TENANT_ID } = require("../../config");

function guest(action, data) {
  return new Promise((resolve, reject) =>
    wx.request({
      url: API_BASE_URL + "/api/payments/checkout/" + action,
      method: "POST",
      data,
      timeout: 15000,
      ...(TENANT_ID ? { header: { "X-Folio-Tenant": TENANT_ID } } : {}),
      success: (r) =>
        matchesTenant(r.header) && r.statusCode === 200
          ? resolve(r.data)
          : reject(new Error()),
      fail: reject,
    }),
  );
}
localizedPage(
  {
    data: {
      guest: false,
      orderNo: "",
      order: null,
      ready: false,
      busy: false,
      error: "",
    },
    onLoad(query) {
      wx.hideShareMenu();
      if (query.ticket) {
        this.ticket = query.ticket;
        this.setData({ guest: true });
        this.refresh();
      }
    },
    input(e) {
      this.ticket = null;
      this.setData({ orderNo: e.detail.value.trim(), ready: false, error: "" });
    },
    async generate() {
      if (this.data.busy || !this.data.orderNo) return;
      this.setData({ busy: true, error: "", ready: false });
      try {
        const { ticket } = await request("/api/agent/checkout-links", {
          method: "POST",
          data: { orderNo: this.data.orderNo },
        });
        this.ticket = ticket;
        this.setData({ ready: true });
      } catch {
        this.setData({ error: "订单已失效或暂不可用" });
      } finally {
        this.setData({ busy: false });
      }
    },
    onShareAppMessage() {
      if (this.data.guest || !this.data.ready || !this.ticket)
        return { path: "/pages/home/index" };
      return {
        title: this.data.copy["核对订单后付款"],
        path: "/pages/checkout/index?ticket=" + encodeURIComponent(this.ticket),
      };
    },
    async refresh() {
      if (this.data.busy) return;
      this.setData({ busy: true, error: "" });
      try {
        const order = await guest("status", { ticket: this.ticket });
        this.setData({ order });
      } catch {
        this.setData({ order: null, error: "订单已失效或暂不可用" });
      } finally {
        this.setData({ busy: false });
      }
    },
    async pay() {
      if (this.data.busy || this.data.order?.status !== "pending") return;
      this.setData({ busy: true, error: "" });
      try {
        const { code } = await new Promise((resolve, reject) =>
          wx.login({ success: resolve, fail: reject }),
        );
        const params = await guest("prepay", { ticket: this.ticket, code });
        await new Promise((resolve, reject) =>
          wx.requestPayment({ ...params, success: resolve, fail: reject }),
        );
      } catch {
        this.setData({ error: "支付未确认，请刷新或联系商家。", busy: false });
        return;
      }
      this.setData({ busy: false });
      await this.refresh();
    },
  },
  "微信收银台",
);
