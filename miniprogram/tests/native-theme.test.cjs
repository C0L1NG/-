const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

for (const app of ["miniprogram", "admin_miniprogram"]) {
  const root = path.resolve(__dirname, "../..", app);
  const read = (file) => readFileSync(path.join(root, file), "utf8");
  const config = JSON.parse(read("app.json"));

  test(app + " ships readable native tab icons and all template assets", () => {
    const dictionary = require(path.join(root, "services/locale-copy.js"));
    for (const tab of config.tabBar.list) {
      assert.ok(config.pages.includes(tab.pagePath));
      const images = [tab.iconPath, tab.selectedIconPath].map((file) =>
        readFileSync(path.join(root, file)),
      );
      assert.ok(!images[0].equals(images[1]));
      for (const image of images) {
        assert.equal(image.toString("ascii", 1, 4), "PNG");
        assert.equal(image.readUInt32BE(16), image.readUInt32BE(20));
        assert.ok(image.length < 40 * 1024);
      }
    }
    for (const page of config.pages) {
      const template = read(page + ".wxml");
      for (const [file] of template.matchAll(/\/assets\/[\w-]+\.png/g)) {
        assert.ok(readFileSync(path.join(root, file)).length, file);
      }
      for (const [, key] of template.matchAll(/copy\['([^']+)'\]/g)) {
        assert.ok(dictionary[key], page + ": " + key);
      }
    }
  });

  test(
    app + " keeps large decimal amounts exact when adding separators",
    () => {
      const context = { module: { exports: {} } };
      vm.runInNewContext(read("services/format.wxs"), context);
      const { amount, brief } = context.module.exports;
      assert.equal(amount("0.00"), "0.00");
      assert.equal(amount("1200.05"), "1,200.05");
      assert.equal(amount("-9007199254740993.01"), "−9,007,199,254,740,993.01");
      assert.equal(amount(undefined), "—");
      assert.equal(brief("2026-10-03T03:10:32Z"), "10-03 03:10 UTC");
    },
  );
}
