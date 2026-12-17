"""Run the REAL frontend/lib/*.ts from a test: transpiled by the project's own TypeScript, executed by node.

`import ... from "@/lib/x"` is followed to frontend/lib/x.ts, so a helper that uses another helper is tested with it.
"""
import json
import pathlib
import shutil
import subprocess

import pytest

FRONT = pathlib.Path(__file__).resolve().parent.parent / "frontend"

_LOADER = """
const ts = require('typescript'), fs = require('fs'), path = require('path'), cache = {};
function load(rel) {
  if (cache[rel]) return cache[rel].exports;
  const m = cache[rel] = { exports: {} };
  const out = ts.transpileModule(fs.readFileSync(path.join(process.cwd(), rel + '.ts'), 'utf8'),
    { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText;
  new Function('module', 'exports', 'require', out)(m, m.exports, (n) => n.startsWith('@/') ? load(n.slice(2))
    : n.startsWith('.') ? load(path.posix.join(path.posix.dirname(rel), n)) : require(n));
  return m.exports;
}
"""


def run_ts(module: str, js: str):
    """The value of `js` (awaited) with the module's exports in scope as T, e.g. run_ts("lib/format", "T.fmtNum(-0, 2)")."""
    node = shutil.which("node")
    if not node or not (FRONT / "node_modules" / "typescript").exists():
        pytest.skip(f"node + frontend/node_modules/typescript are needed to execute {module}.ts")
    r = subprocess.run([node, "-e", _LOADER + f"const T = load({json.dumps(module)}); "
                        + f"(async () => console.log(JSON.stringify(await ({js}))))();"],
                       cwd=FRONT, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)
