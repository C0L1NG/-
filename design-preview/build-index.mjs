// Keep shared preview links stable while refreshing assets after each build.
import { createHash } from 'node:crypto';
import { readFile, writeFile } from 'node:fs/promises';
let html = await readFile('index.html', 'utf8');
for (const asset of ['app.css', 'app.js']) {
  const bytes = await readFile('dist/' + asset);
  const hash = createHash('sha256').update(bytes).digest('hex').slice(0, 12);
  html = html.replace('./' + asset + '"', './' + asset + '?v=' + hash + '"');
}
await writeFile('dist/index.html', html);
