const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

test("poster scales the full QR layout into high resolution and removes its private source file", async () => {
  const files = new Set();
  let scale, crop, exported, page;
  const image = {
    set src(value) {
      assert(files.has(value));
      this.onload();
    },
  };
  const canvas = {
    createImage: () => image,
    getContext: () => ({
      scale(x, y) {
        scale = [x, y];
      },
      fillRect() {},
      fillText() {},
      drawImage(_, ...coordinates) {
        crop = coordinates;
      },
    }),
  };
  const selector = {
    in: () => selector,
    select: () => selector,
    fields: () => selector,
    exec: (ready) => ready([{ node: canvas, width: 300, height: 450 }]),
  };
  vm.runInNewContext(
    fs.readFileSync("miniprogram/pages/referral/index.js", "utf8"),
    {
      require: () => ({
        localizedPage: (value) => {
          page = value;
        },
      }),
      wx: {
        createSelectorQuery: () => selector,
        env: { USER_DATA_PATH: "/tmp" },
        getFileSystemManager: () => ({
          writeFile({ filePath, success }) {
            files.add(filePath);
            success();
          },
          unlink({ filePath }) {
            files.delete(filePath);
          },
        }),
        canvasToTempFilePath(options) {
          exported = [options.destWidth, options.destHeight];
          options.success({ tempFilePath: "/tmp/poster" });
        },
      },
    },
  );
  assert.equal(
    await page.drawPoster("TEST", "data:image/png;base64,aGk=", () => true),
    "/tmp/poster",
  );
  assert.deepEqual(scale, [2, 2]);
  assert.deepEqual(crop, [86, 330, 428, 428]);
  assert.deepEqual(exported, [1200, 1800]);
  assert.equal(files.size, 0);
});
