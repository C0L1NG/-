const { localizedPage } = require("../../services/locale");
const colors = require("../../services/poster-colors");
const { request } = require("../../services/api");

localizedPage(
  {
    data: { referral: null, loading: true, error: "", canSave: false },

    onLoad() {
      this.load();
    },
    onUnload() {
      this._revision = (this._revision || 0) + 1;
    },
    onLanguageChange() {
      this.load();
    },
    load() {
      const revision = (this._revision = (this._revision || 0) + 1);
      const current = () => revision === this._revision;
      this.posterPath = "";
      this.setData({ loading: true, error: "", canSave: false });
      return (getApp().ready || Promise.resolve())
        .then(() =>
          Promise.all([
            request("/api/agent/referral"),
            request("/api/agent/mini-program-code"),
          ]),
        )
        .then(async ([referral, code]) => {
          if (!current()) return;
          this.setData({ referral });
          const path = await this.drawPoster(
            referral.referralCode,
            code.imageDataUrl,
            current,
          );
          if (!current() || !path) return;
          this.posterPath = path;
          this.setData({ canSave: true });
        })
        .catch(() => {
          if (current()) this.setData({ error: "海报生成失败，请重试。" });
        })
        .finally(() => {
          if (current()) this.setData({ loading: false });
        });
    },
    async drawPoster(code, imageDataUrl, current) {
      const match =
        /^data:(image\/(?:png|jpeg))(?:;[^,]*)?;base64,([a-zA-Z0-9+/=]+)$/.exec(
          imageDataUrl,
        );
      if (!match) throw new Error("Invalid QR image");
      const [surface] = await new Promise((resolve) =>
        wx
          .createSelectorQuery()
          .in(this)
          .select("#poster")
          .fields({ node: true, size: true })
          .exec(resolve),
      );
      if (!current()) return;
      if (!surface?.node || !surface.width || !surface.height)
        throw new Error("Poster canvas unavailable");
      const { node: canvas, width, height } = surface;
      const fs = wx.getFileSystemManager();
      const path =
        wx.env.USER_DATA_PATH +
        "/agent-code-" +
        Date.now() +
        "-" +
        Math.random().toString(36).slice(2) +
        (match[1] === "image/png" ? ".png" : ".jpg");
      try {
        await new Promise((resolve, reject) =>
          fs.writeFile({
            filePath: path,
            data: match[2],
            encoding: "base64",
            success: resolve,
            fail: reject,
          }),
        );
        const image = canvas.createImage();
        await new Promise((resolve, reject) => {
          image.onload = resolve;
          image.onerror = reject;
          image.src = path;
        });
        if (!current()) return;
        const density = Math.max(2, 1200 / width);
        canvas.width = Math.round(width * density);
        canvas.height = Math.round(height * density);
        const ctx = canvas.getContext("2d");
        ctx.scale(canvas.width / 600, canvas.height / 900);
        ctx.fillStyle = colors.surface;
        ctx.fillRect(0, 0, 600, 900);
        ctx.fillStyle = colors.primary;
        ctx.fillRect(0, 0, 600, 275);
        ctx.fillStyle = colors.gold;
        ctx.font = "bold 46px sans-serif";
        ctx.fillText(
          this.data.language === "en" ? "Join my team" : "加入我的团队",
          52,
          145,
          496,
        );
        ctx.fillStyle = colors.surface;
        ctx.font = "26px sans-serif";
        ctx.fillText(
          this.data.language === "en"
            ? "Scan to open the mini program"
            : "扫描小程序码打开",
          52,
          207,
          496,
        );
        ctx.drawImage(image, 86, 330, 428, 428);
        ctx.fillStyle = colors.gain;
        ctx.font = "bold 32px sans-serif";
        ctx.fillText(code, 60, 837, 480);
        return await new Promise((resolve, reject) =>
          wx.canvasToTempFilePath({
            canvas,
            x: 0,
            y: 0,
            width: canvas.width,
            height: canvas.height,
            destWidth: canvas.width,
            destHeight: canvas.height,
            fileType: "png",
            success: ({ tempFilePath }) => resolve(tempFilePath),
            fail: reject,
          }),
        );
      } finally {
        fs.unlink({ filePath: path, fail() {} });
      }
    },
    savePoster() {
      if (!this.posterPath) return;
      wx.saveImageToPhotosAlbum({
        filePath: this.posterPath,
        success: () =>
          wx.showToast({
            title: this.data.language === "en" ? "Poster saved" : "海报已保存",
          }),
        fail: ({ errMsg = "" } = {}) => {
          if (/auth deny|authorize no response|permission/i.test(errMsg)) {
            wx.showModal({
              title: this.data.language === "en" ? "Photo access" : "相册权限",
              content:
                this.data.language === "en"
                  ? "Allow photo access in Settings, then save again."
                  : "请在设置中允许访问相册，再重新保存。",
              success: ({ confirm }) => {
                if (confirm) wx.openSetting();
              },
            });
          } else {
            this.setData({ error: "保存失败，请重试。" });
          }
        },
      });
    },
  },
  "推广获客",
);
