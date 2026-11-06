import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, realpathSync, writeFileSync } from 'node:fs';
import { dirname, isAbsolute, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const desktop = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const source = resolve(desktop, '..');
const common = execFileSync('git', ['rev-parse', '--path-format=absolute', '--git-common-dir'], {
  cwd: source, encoding: 'utf8',
}).trim();
const requested = process.argv[2] ?? process.env.SAI_DESKTOP_REPOSITORY ?? dirname(common);
if (!isAbsolute(requested)) throw new Error('The deployment repository must be an absolute path.');
const repository = realpathSync(requested);
if (!existsSync(resolve(repository, 'sai/runtime/server.py')) || !existsSync(resolve(repository, 'config/sai.yaml'))) {
  throw new Error('The deployment repository must contain Sai and its configuration.');
}
if (!existsSync(resolve(repository, '.git/HEAD'))) {
  throw new Error('Use a stable main checkout, not a disposable worktree.');
}
if (!existsSync(resolve(source, 'ui/dist/index.html'))) {
  throw new Error('Build ui/dist before preparing the installer.');
}
const resources = resolve(desktop, 'src-tauri/resources');
mkdirSync(resources, { recursive: true });
writeFileSync(resolve(resources, 'launch.json'), JSON.stringify({
  version: 1,
  executable: 'python',
  args: ['-m', 'sai.runtime.server'],
  working_directory: repository,
  sai_root: repository,
  port: 8787,
  ui_dist: null,
}, null, 2) + '\n');
console.log(`Prepared launch.json for ${repository}`);
