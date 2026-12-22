// Standalone WeChat packages must use the same response policy.
function matchesTenant(headers) {
  if (!TENANT_ID) return true;
  if (!headers || typeof headers !== "object") return false;
  const keys = Object.keys(headers).filter(
    (name) => name.toLowerCase() === "x-folio-tenant",
  );
  return keys.length === 1 && headers[keys[0]] === TENANT_ID;
}
const { API_BASE_URL, TENANT_ID } = require("../config");
const messages = {
  INSUFFICIENT_BALANCE: "可用余额不足，或仍有退款待处理。",
  REFUND_REVIEW_REQUIRED: "有退款正在核对，请等待核对完成后继续操作。",
  VERIFIED_PAYOUT_ACCOUNT_REQUIRED: "请选择当前已核验的收款账户。",
  IDEMPOTENCY_CONFLICT: "申请内容与原记录不一致，请先核对原申请结果。",
  REFERRAL_NOT_FOUND: "邀请链接不可用",
  THIRD_LEVEL_FORBIDDEN: "二级伙伴不能继续招募代理",
  INVALID_REFERRAL_CODE: "邀请码无效，请重新扫码。",
  SELF_REFERRAL: "不能绑定自己的邀请码。",
  PARENT_ALREADY_BOUND: "此账户已有直属导师。",
  AGENT_HAS_TEAM: "已有直属团队，不能成为二级伙伴。",
  SESSION_REVOKED: "登录状态已失效，请重新登录。",
};
let loginFlight = null;
let epoch = 0;
const logoutKey = "folio_manual_logout";
function manualLogout() {
  try {
    return wx.getStorageSync(logoutKey) === true;
  } catch {
    return true;
  }
}
let stopped = manualLogout();
const cancelled = () =>
  Object.assign(new Error("会话已退出，请重新登录"), {
    code: "SESSION_CANCELLED",
  });
function current(value) {
  return value === epoch && !stopped;
}
let loginReferral = "";

function send(path, options = {}) {
  return new Promise((resolve, reject) =>
    wx.request({
      url: `${API_BASE_URL}${path}`,
      method: options.method || "GET",
      timeout: 15000,
      data: options.data,
      header: {
        ...(TENANT_ID ? { "X-Folio-Tenant": TENANT_ID } : {}),
        Authorization: `Bearer ${options.token ?? (wx.getStorageSync("agent_access_token") || "")}`,
        "Content-Type": "application/json",
      },
      success: ({ statusCode, data, header }) =>
        !matchesTenant(header)
          ? reject(
              Object.assign(new Error("TENANT_MISMATCH"), { statusCode: 403 }),
            )
          : statusCode >= 200 && statusCode < 300
            ? resolve(data)
            : reject(
                Object.assign(
                  new Error(
                    messages[data?.code] ||
                      data?.message ||
                      "请求未能完成，请稍后重试。",
                  ),
                  { statusCode, data },
                ),
              ),
      fail: ({ errMsg = "" } = {}) =>
        reject(
          Object.assign(new Error("请求未能完成，请稍后重试。"), {
            code: errMsg.includes("timeout")
              ? "NETWORK_TIMEOUT"
              : "NETWORK_UNAVAILABLE",
          }),
        ),
    }),
  );
}
function login(referralCode, renew = false) {
  if (renew && stopped) return Promise.reject(cancelled());
  stopped = false;
  const attemptEpoch = epoch;
  if (loginFlight) {
    if (referralCode && referralCode !== loginReferral)
      return loginFlight.then(() => {
        if (!current(attemptEpoch)) throw cancelled();
        return login(referralCode);
      });
    return loginFlight;
  }
  loginReferral = referralCode || "";
  const flight = new Promise((resolve, reject) =>
    wx.login({
      success: ({ code }) => {
        if (!current(attemptEpoch)) return reject(cancelled());
        if (!code) return reject(new Error("微信登录失败"));
        send("/api/auth/wechat/login", {
          method: "POST",
          data: { code, ...(referralCode ? { referralCode } : {}) },
        })
          .then((result) => {
            if (!current(attemptEpoch)) throw cancelled();
            wx.setStorageSync("agent_access_token", result.accessToken);
            if (!renew) wx.removeStorageSync(logoutKey);
            if (result.agent?.id)
              wx.setStorageSync("agent_user_id", result.agent.id);
            resolve(result);
          })
          .catch(reject);
      },
      fail: reject,
    }),
  ).finally(() => {
    if (loginFlight === flight) loginFlight = null;
  });
  loginFlight = flight;
  return flight;
}
function clearSession() {
  epoch += 1;
  stopped = true;
  loginFlight = null;
  wx.removeStorageSync("agent_access_token");
  wx.removeStorageSync("agent_user_id");
  if (typeof getApp === "function") {
    getApp().globalData.authenticated = false;
    getApp().globalData.loggedOut = true;
    getApp().clearReferral?.();
    getApp().lastBoundReferral = "";
  }
  // Destroy every cached tab page before waiting for any network response.
  if (typeof wx.reLaunch === "function")
    wx.reLaunch({ url: "/pages/profile/index" });
}
function request(path, options = {}) {
  const requestEpoch = epoch;
  if (stopped) return Promise.reject(cancelled());
  return send(path, options)
    .then((result) => {
      if (!current(requestEpoch)) throw cancelled();
      return result;
    })
    .catch(async (error) => {
      if (!current(requestEpoch)) throw error;
      const mayRenew =
        error.statusCode === 401 &&
        error.data?.code !== "SESSION_REVOKED" &&
        !options.noRenew &&
        !(
          typeof getApp === "function" &&
          getApp().globalData.authenticated === false
        );
      if (!mayRenew) {
        if ([401, 403].includes(error.statusCode)) clearSession();
        throw error;
      }
      try {
        // Single-flight renewal; POST callers supply business idempotency keys.
        await login(undefined, true);
        if (!current(requestEpoch)) throw cancelled();
        const result = await send(path, options);
        if (!current(requestEpoch)) throw cancelled();
        return result;
      } catch (failure) {
        if (current(requestEpoch) && [401, 403].includes(failure.statusCode))
          clearSession();
        throw failure;
      }
    });
}

module.exports = {
  matchesTenant,
  request,
  login,
  bindParent: (referralCode) =>
    request("/api/agent/bind-parent", {
      method: "POST",
      data: { referralCode },
    }),
  beginLogin: () => {
    stopped = false;
    return epoch;
  },
  getEpoch: () => epoch,
  isCurrent: current,
  logout: () => {
    const token = wx.getStorageSync("agent_access_token") || "";
    try {
      wx.setStorageSync(logoutKey, true);
    } catch {
      /* Always clear the live session. */
    }
    clearSession();
    return send("/api/agent/logout", { method: "POST", token });
  },
};
