const { cp, mkdtemp, readFile, rm, writeFile } = require("node:fs/promises");
const { tmpdir } = require("node:os");
const { join, resolve } = require("node:path");

const projects = [
  ["miniprogram", process.env.AGENT_WX_CI_APP_ID, process.env.AGENT_WX_CI_KEY],
  [
    "admin_miniprogram",
    process.env.ADMIN_WX_CI_APP_ID,
    process.env.ADMIN_WX_CI_KEY,
  ],
];

async function compile() {
  for (const [folder, appid, key] of projects)
    if (!/^wx[a-f\d]{16}$/i.test(appid || "") || !key)
      throw new Error(`Missing compile credentials for ${folder}`);
  if (projects[0][1] === projects[1][1])
    throw new Error("Use separate WeChat AppIDs for agent and admin");

  const a = require("../miniprogram/config"),
    b = require("../admin_miniprogram/config");
  for (const key of ["TENANT_ID", "WEB_BASE_URL", "API_BASE_URL"])
    if (!a[key] || a[key] !== b[key] || a[key].includes("example.com"))
      throw new Error("Invalid tenant build");
  const ci = require("miniprogram-ci");
  const directory = await mkdtemp(join(tmpdir(), "commission-wechat-"));
  try {
    for (const [folder, appid, key] of projects) {
      const projectPath = join(directory, folder);
      await cp(resolve(__dirname, "..", folder), projectPath, {
        recursive: true,
      });
      const configPath = join(projectPath, "project.config.json");
      const config = JSON.parse(await readFile(configPath, "utf8"));
      if (config.appid !== appid)
        throw new Error("AppID differs from configured tenant");
      await writeFile(configPath, JSON.stringify({ ...config, appid }));
      const privateKeyPath = join(directory, `${folder}.key`);
      await writeFile(privateKeyPath, key, { mode: 0o600 });
      const project = new ci.Project({
        appid,
        type: "miniProgram",
        projectPath,
        privateKeyPath,
        ignores: ["node_modules/**/*", "tests/**/*"],
      });
      await ci.getCompiledResult(
        {
          project,
          setting: { useProjectConfig: true },
        },
        join(directory, `${folder}.zip`),
      );
      console.log(`Compiled ${folder}`);
    }
  } finally {
    await rm(directory, { recursive: true, force: true });
  }
}

compile().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
