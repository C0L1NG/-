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
let loginFlight = null;
let epoch = 0;
let stopped = false;
const cancelled = () =>
  Object.assign(new Error("会话已退出，请重新登录"), {
    code: "SESSION_CANCELLED",
  });
function current(value) {
  return value === epoch && !stopped;
}
function send(path, options = {}) {
  return new Promise((resolve, reject) =>
    wx.request({
      url: API_BASE_URL + path,
      method: options.method || "GET",
      timeout: 15000,
      data: options.data,
      header: {
        ...(TENANT_ID ? { "X-Folio-Tenant": TENANT_ID } : {}),
        ...(options.otp ? { "X-Admin-OTP": options.otp } : {}),
        Authorization:
          "Bearer " +
          (options.token ?? (wx.getStorageSync("admin_access_token") || "")),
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
                  new Error(data?.message || data?.code || "请求失败"),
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
function login(credentials, renew = false, otp = "") {
  if (renew && stopped) return Promise.reject(cancelled());
  stopped = false;
  const attemptEpoch = epoch;
  if (loginFlight) return loginFlight;
  const flight = Promise.resolve()
    .then(() =>
      credentials
        ? send("/api/auth/admin/login", {
            method: "POST",
            otp,
            data: credentials,
          })
        : new Promise((resolve, reject) =>
            wx.login({
              success: ({ code }) => {
                if (!current(attemptEpoch)) return reject(cancelled());
                return send("/api/auth/wechat/admin-login", {
                  method: "POST",
                  otp,
                  data: { code },
                })
                  .then(resolve)
                  .catch(reject);
              },
              fail: reject,
            }),
          ),
    )
    .then((result) => {
      if (!current(attemptEpoch)) throw cancelled();
      wx.setStorageSync("admin_access_token", result.accessToken);
      wx.setStorageSync(
        "admin_login_method",
        credentials ? "password" : "wechat",
      );
      return result;
    })
    .finally(() => {
      if (loginFlight === flight) loginFlight = null;
    });
  loginFlight = flight;
  return flight;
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
      if ([401, 403].includes(error.statusCode)) clearSession();
      throw error;
    });
}
function clearSession() {
  epoch += 1;
  stopped = true;
  loginFlight = null;
  wx.removeStorageSync("admin_access_token");
  wx.removeStorageSync("admin_login_method");
  if (typeof wx.reLaunch === "function")
    wx.reLaunch({ url: "/pages/login/index" });
}
function logout() {
  const token = wx.getStorageSync("admin_access_token") || "";
  clearSession();
  return send("/api/auth/admin/logout", { method: "POST", token });
}
module.exports = {
  request,
  login,
  logout,
  getEpoch: () => epoch,
  isCurrent: current,
};
