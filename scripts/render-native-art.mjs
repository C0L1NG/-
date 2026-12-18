// Run with node_modules/.bin/tsx --tsconfig web/tsconfig.json scripts/render-native-art.mjs after changing the Web engraving.
import { createRequire } from "node:module";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { BalanceArt, Monogram } from "../web/components/finance-art.tsx";

const root = fileURLToPath(new URL("../", import.meta.url));
const web = createRequire(resolve(root, "web/package.json"));
const { createElement } = web("react");
const { renderToStaticMarkup } = web("react-dom/server");
const icons = web("lucide-react");
const sharp = createRequire(web.resolve("next/package.json"))("sharp");
const palette = web("../design/tokens.json").native;
for (const [folder, tabs] of Object.entries({
  miniprogram: {
    home: "House",
    progress: "Activity",
    ledger: "ReceiptText",
    profile: "UserRound",
  },
  admin_miniprogram: {
    dashboard: "ChartColumn",
    team: "Network",
    audit: "ShieldCheck",
  },
})) {
  const output = resolve(root, folder, "assets");
  await mkdir(output, { recursive: true });
  async function render(
    name,
    component,
    width = 72,
    height = width,
    props = {},
  ) {
    const svg = renderToStaticMarkup(createElement(component, props));
    await sharp(Buffer.from(svg), { density: 288 })
      .resize(width, height)
      .png()
      .toFile(resolve(output, name + ".png"));
  }
  await render("vault", BalanceArt, 1000, 575);
  await render("mark", Monogram, 132);
  const icon = (file, kind, color = palette.gain, strokeWidth = 1.8) =>
    render(file, icons[kind], 72, 72, { color, strokeWidth });
  for (const [name, kind] of Object.entries(tabs)) {
    await icon(name, kind, palette.muted);
    await icon(name + "-active", kind, palette.gain, 2.2);
  }
  await icon("globe", "Globe2", palette.muted);
  await icon("withdraw", "ArrowDownToLine", palette.primary);
  if (folder === "miniprogram") {
    await icon("eye", "Eye", "#d6e7e0");
    await icon("hidden", "EyeOff", "#d6e7e0");
    await icon("share", "Share2", "#ffffff");
    await icon("bag", "ShoppingBag");
    await icon("partners", "UsersRound", "#946427");
    await icon("refund", "RotateCcw", palette.danger);
    await icon("invite", "QrCode");
  } else {
    await icon("verify", "ShieldCheck", "#c4e6d8");
    await icon("statement", "ReceiptText", "#ffffff");
    await icon("order", "ReceiptText");
  }
}
