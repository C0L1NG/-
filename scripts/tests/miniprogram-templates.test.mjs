import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { resolve } from "node:path";
import test from "node:test";

function checkBindings(template, file) {
  // Each binding ends before the next binding begins. Reject a missing close
  // even when a later, unrelated binding ends on the same line.
  const bindings = template.matchAll(/\{\{|\}\}/g);
  let open;
  for (const match of bindings) {
    const line = template.slice(0, match.index).split("\n").length;
    if (match[0] === "{{") {
      assert.equal(open, undefined, `${file}:${open} missing }}`);
      open = line;
    } else {
      assert.ok(open, `${file}:${line} unmatched }}`);
      open = undefined;
    }
  }
  assert.equal(open, undefined, `${file}:${open} missing }}`);
}

for (const root of ["miniprogram", "admin_miniprogram"]) {
  test(`${root} WXML has balanced binding delimiters`, () => {
    const files = readdirSync(root, { recursive: true }).filter((file) =>
      file.endsWith(".wxml"),
    );
    assert.ok(files.length > 0);
    for (const relative of files) {
      const file = resolve(root, relative);
      checkBindings(readFileSync(file, "utf8"), file);
    }
  });
}
