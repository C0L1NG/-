const { localizedPage } = require("../../services/locale");
const { login } = require("../../services/api");
localizedPage(
  {
    otp(e) {
      this.setData({ otp: e.detail.value });
    },
    data: { otp: "", username: "", password: "", error: "", busy: false },
    username(e) {
      this.setData({ username: e.detail.value });
    },
    password(e) {
      this.setData({ password: e.detail.value });
    },
    submit() {
      this.run({ username: this.data.username, password: this.data.password });
    },
    wechat() {
      this.run();
    },
    run(credentials) {
      this.setData({ busy: true, error: "" });
      login(credentials, false, this.data.otp)
        .then(() => {
          this.setData({ password: "" });
          wx.switchTab({ url: "/pages/dashboard/index" });
        })
        .catch((e) =>
          this.setData({
            error: e.data?.code?.startsWith("ADMIN_OTP_")
              ? "请输入最新的动态码"
              : e.message,
          }),
        )
        .finally(() => this.setData({ busy: false, otp: "" }));
    },
  },
  "老板总控登录",
);
