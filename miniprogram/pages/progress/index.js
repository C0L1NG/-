const { localizedPage } = require("../../services/locale");
const { syncPrivacy } = require("../../services/privacy");
const { request } = require("../../services/api");
localizedPage(
  {
    data: {
      hidden: true,
      summary: null,
      loading: true,
      error: "",
      share: 0,
      hasMix: false,
    },
    onShow() {
      syncPrivacy(this);
      return this.load();
    },
    onHide() {
      this._revision = (this._revision || 0) + 1;
    },
    onUnload() {
      this.onHide();
    },
    onPullDownRefresh() {
      return this.load().finally(() => wx.stopPullDownRefresh());
    },
    async load() {
      const revision = (this._revision = (this._revision || 0) + 1);
      this.setData({ loading: true, error: "" });
      try {
        await getApp().ready;
        if (revision !== this._revision) return;
        const summary = await request("/api/agent/progress");
        if (revision !== this._revision) return;
        const total = Number(summary.monthEarned);
        const own = Number(summary.ownEarnings);
        const hasMix =
          total > 0 && own >= 0 && Number(summary.teamEarnings) >= 0;
        this.setData({
          summary,
          hasMix,
          share: hasMix ? Math.min(100, Math.round((own / total) * 100)) : 0,
        });
      } catch (error) {
        if (revision === this._revision)
          this.setData({
            error: error.message || "加载失败",
            ...([401, 403].includes(error.statusCode) ? { summary: null } : {}),
          });
      } finally {
        if (revision === this._revision) this.setData({ loading: false });
      }
    },
    openTeam() {
      wx.navigateTo({ url: "/pages/team/index" });
    },
  },
  "进展",
);
