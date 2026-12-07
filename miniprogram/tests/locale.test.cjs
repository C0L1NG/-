const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

for (const folder of ["miniprogram", "admin_miniprogram"]) {
  test(
    folder +
      " switches native labels and retains page data when returning to a cached screen",
    () => {
      const app = require("../../" + folder + "/app.json");
      const tabs = [];
      let current, title, stored;
      const source = path.resolve(folder, "services/locale.js");
      const module = { exports: {} };
      vm.runInNewContext(fs.readFileSync(source, "utf8"), {
        module,
        require: (name) => {
          const dependency = { exports: {} };
          const file = path.resolve(path.dirname(source), name + ".js");
          vm.runInNewContext(fs.readFileSync(file, "utf8"), {
            module: dependency,
          });
          return dependency.exports;
        },
        Page: (value) => {
          current = value;
        },
        wx: {
          getStorageSync: () => stored,
          setStorageSync: (_, value) => {
            stored = value;
          },
          setTabBarItem: ({ index, text }) => {
            tabs[index] = text;
          },
          setNavigationBarTitle: ({ title: value }) => {
            title = value;
          },
        },
      });
      const buildPage = (route, heading) => {
        module.exports.localizedPage(
          { data: { query: "real order" } },
          heading,
        );
        const instance = {
          ...current,
          route,
          setData(patch) {
            Object.assign(this.data, patch);
          },
        };
        instance.onLoad();
        return instance;
      };
      const first = buildPage(app.tabBar.list[0].pagePath, "首页");
      const second = buildPage(app.tabBar.list[1].pagePath, "我的");
      first.setData({ error: "加载失败" });
      first.toggleLanguage();
      assert.equal(title, "Home");
      assert.equal(first.data.error, "Could not load data");
      assert.equal(first.data.query, "real order");
      assert.equal(tabs[0], folder === "miniprogram" ? "Home" : "Overview");
      second.onShow();
      assert.equal(title, "Profile");
      second.toggleLanguage();
      first.onShow();
      assert.equal(first.data.error, "加载失败");
    },
  );
}
