#!/usr/bin/env python3
"""Cases for the review-worktree Antigravity plugin and side-panel server."""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
GEMINI_DIR = os.path.dirname(TESTS_DIR)
PROMPTS_DIR = os.path.dirname(GEMINI_DIR)
REPO_ROOT = os.path.dirname(os.path.dirname(PROMPTS_DIR))
PLUGIN_DIR = os.path.join(GEMINI_DIR, "config", "plugins", "review-worktree")
SIDECAR_DIR = os.path.join(PLUGIN_DIR, "sidecars", "launcher")
MAIN_MJS = os.path.join(SIDECAR_DIR, "main.mjs")
REAL_LOADER = os.path.expanduser(
    "~/.gemini/antigravity/lib/node_modules/sidecar_sdk/register_loader.js"
)

NODE_SUITE_MJS = r"""
import { open as openFile } from 'node:fs/promises';
import vm from 'node:vm';
import { pathToFileURL } from 'node:url';

const [mainPath, stubBin, startedFifo, releaseFifo, symlinkMain] = process.argv.slice(2);
const checks = [];
function check(name, ok, detail = '') {
  checks.push({ name, ok: Boolean(ok), detail: detail ? String(detail) : '' });
}

delete process.env.ANTIGRAVITY_AGENTAPI_EXE;
process.env.ANTIGRAVITY_LS_ADDRESS = '127.0.0.1:1';
process.env.ANTIGRAVITY_CSRF_TOKEN = 'csrf-test';
process.env.ANTIGRAVITY_SIDECAR_WEB_PORT = '0';
process.env.ANTIGRAVITY_SIDECAR_UI_TOKEN = 'secret-sidecar-token';
process.env.REVIEW_WORKTREE_BIN = stubBin;

const mod = await import(pathToFileURL(mainPath).href);
const { validateReviewUrl, reviewWorktreeExecutable, isMainModule, PAGE_HTML, createApp } = mod;

delete process.env.ANTIGRAVITY_SIDECAR_UI_TOKEN;
let missingTokenThrew = false;
try {
  createApp();
} catch {
  missingTokenThrew = true;
}
process.env.ANTIGRAVITY_SIDECAR_UI_TOKEN = 'secret-sidecar-token';
check('createApp refuses to start without ANTIGRAVITY_SIDECAR_UI_TOKEN', missingTokenThrew);

check(
  'isMainModule resolves symbolic links and rejects empty or missing paths',
  isMainModule(mainPath) === true &&
    isMainModule(symlinkMain) === true &&
    isMainModule('') === false &&
    isMainModule(mainPath + '-does-not-exist') === false,
);

check(
  'PAGE_HTML places padding on <main> so preload.js body reset preserves layout',
  /main\s*\{[^}]*padding:\s*16px/i.test(PAGE_HTML) && !/body\s*\{[^}]*padding:/i.test(PAGE_HTML),
);

for (const good of [
  'review-worktree:CE',
  'REVIEW-WORKTREE:ℂW2',
  'review-worktree:ωW3',
  'review-worktree:///INFRA2',
  'review-worktree:///INFRA2/',
  'review-worktree:top/1234',
  'review-worktree:top/abc',
  'review-worktree:%E2%84%82W2?from=chat#frag',
]) {
  const err = validateReviewUrl(good);
  check(`validateReviewUrl accepts ${good}`, err === null, err || '');
}

for (const bad of [
  '',
  null,
  123,
  'review-worktree:' + 'A'.repeat(600),
  'https://example.com',
  'file:///etc/passwd',
  'CE',
  'review-worktree:',
  'review-worktree:///',
  'review-worktree://W0',
  'review-worktree://',
  'review-worktree:////W1',
  'review-worktree:/W1',
  'review-worktree:W1///',
  'review-worktree:%2f',
  'review-worktree:%2f%2fW1',
  'review-worktree:%2f%2f%2f',
  'review-worktree:%2f%2f%2fW1',
  'review-worktree:W1%2f',
  'review-worktree:.',
  'review-worktree:..',
  'review-worktree:W1/../../etc/passwd',
  'review-worktree:top/%2e%2e',
  'review-worktree:W1//W2',
  'review-worktree:W1?\ufeff',
  'review-worktree:%00W1',
  'review-worktree:%20',
  'review-worktree:%ZZ',
  'review-worktree:CE\nrm',
  'review-worktree:CE\x03',
  'review-worktree:CE extra',
]) {
  const err = validateReviewUrl(bad);
  check(`validateReviewUrl rejects ${String(bad).slice(0, 32)}`, typeof err === 'string' && err.length > 0);
}

check(
  'reviewWorktreeExecutable honors REVIEW_WORKTREE_BIN and HOME fallback',
  reviewWorktreeExecutable({ REVIEW_WORKTREE_BIN: '/custom/rw', HOME: '/h' }) === '/custom/rw' &&
    reviewWorktreeExecutable({ HOME: '/Users/alice' }) === '/Users/alice/.local/bin/review-worktree',
);

const app = createApp();
const server = await app.run();
try {
  const port = server.address().port;
  const baseUrl = `http://127.0.0.1:${port}`;
  const token = 'secret-sidecar-token';
  const authHeaders = { 'Content-Type': 'application/json', 'X-Sidecar-Token': token };

  const rootRes = await fetch(`${baseUrl}/`);
  const html = await rootRes.text();
  const preloadRes = await fetch(`${baseUrl}/preload.js`);
  const preloadCode = await preloadRes.text();

  check(
    'GET / serves UTF-8 HTML loading /preload.js',
    rootRes.status === 200 &&
      (rootRes.headers.get('content-type') || '').toLowerCase().includes('utf-8') &&
      html.includes('<script src="/preload.js"></script>'),
  );
  check('GET /preload.js serves Sidecar SDK bridge', preloadRes.status === 200 && preloadCode.includes('window.sidecar'));

  const noAuth = await fetch(`${baseUrl}/open`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url: 'review-worktree:CE' }),
  });
  const badAuth = await fetch(`${baseUrl}/open`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Sidecar-Token': 'wrong' },
    body: JSON.stringify({ url: 'review-worktree:CE' }),
  });
  check('POST /open enforces X-Sidecar-Token', noAuth.status === 401 && badAuth.status === 401);

  for (const badBody of [{}, { url: 'https://example.com' }, { url: 'review-worktree:%2f%2fW0' }, { url: 'review-worktree:%2f' }]) {
    const r = await fetch(`${baseUrl}/open`, {
      method: 'POST',
      headers: authHeaders,
      body: JSON.stringify(badBody),
    });
    const j = await r.json();
    check(`POST /open rejects ${JSON.stringify(badBody)} with 400`, r.status === 400 && j.ok === false && Boolean(j.error));
  }

  const okRes = await fetch(`${baseUrl}/open`, {
    method: 'POST',
    headers: authHeaders,
    body: JSON.stringify({ url: 'review-worktree:ℂW2' }),
  });
  check('POST /open invokes review-worktree and returns ok', okRes.status === 200 && (await okRes.json()).ok === true);

  const reencRes = await fetch(`${baseUrl}/open`, {
    method: 'POST',
    headers: authHeaders,
    body: JSON.stringify({ url: 'review-worktree:weird%25%3f%23id' }),
  });
  check('POST /open re-encodes %, ?, and # before spawning review-worktree', reencRes.status === 200 && (await reencRes.json()).ok === true);

  const startedReader = openFile(startedFifo, 'r').then(async (fh) => {
    try {
      return await fh.readFile('utf-8');
    } finally {
      await fh.close();
    }
  });
  const dupAPromise = fetch(`${baseUrl}/open`, {
    method: 'POST',
    headers: authHeaders,
    body: JSON.stringify({ url: 'review-worktree:DEDUP' }),
  });
  await startedReader;
  const dupBPromise = fetch(`${baseUrl}/open`, {
    method: 'POST',
    headers: authHeaders,
    body: JSON.stringify({ url: 'review-worktree:///DEDUP/' }),
  });
  const releaseWriter = await openFile(releaseFifo, 'w');
  await releaseWriter.writeFile('release\n');
  await releaseWriter.close();
  const [dupA, dupB] = await Promise.all([dupAPromise, dupBPromise]);
  check(
    'concurrent POST /open calls for the same target share one in-flight launch',
    dupA.status === 200 && dupB.status === 200 && (await dupA.json()).ok === true && (await dupB.json()).ok === true,
  );

  const exit2Res = await fetch(`${baseUrl}/open`, {
    method: 'POST',
    headers: authHeaders,
    body: JSON.stringify({ url: 'review-worktree:EXIT2' }),
  });
  check(
    'POST /open maps exit status 2 to HTTP 400',
    exit2Res.status === 400 && ((await exit2Res.json()).error || '').includes('Invalid worktree identifier'),
  );

  const stdoutErrRes = await fetch(`${baseUrl}/open`, {
    method: 'POST',
    headers: authHeaders,
    body: JSON.stringify({ url: 'review-worktree:STDOUTERR' }),
  });
  check(
    'POST /open falls back to stdout when failing process writes nothing to stderr',
    stdoutErrRes.status === 500 && ((await stdoutErrRes.json()).error || '').includes('stdout diagnostic'),
  );

  const inlineMatch = [...html.matchAll(/<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/gi)];
  check('HTML contains exactly one inline script', inlineMatch.length === 1);
  const inlineCode = inlineMatch[0][1];

  async function runFrontend({ locationSearch = '', injectedSearch, clickClose = false, fetchOverride }) {
    const makeEl = (id, hidden = false) => {
      const listeners = new Map();
      return {
        id,
        hidden,
        textContent: '',
        style: {},
        addEventListener(type, fn) {
          if (!listeners.has(type)) listeners.set(type, []);
          listeners.get(type).push(fn);
        },
        dispatch(type) {
          for (const fn of listeners.get(type) || []) fn({ preventDefault() {} });
        },
      };
    };
    const els = {
      status: makeEl('status'),
      error: makeEl('error', true),
      close: makeEl('close', true),
    };
    const parentMessages = [];
    const docListeners = new Map();
    const documentObj = {
      readyState: 'loading',
      body: { style: {} },
      documentElement: { style: { setProperty() {} } },
      querySelectorAll() { return []; },
      addEventListener(type, fn) {
        if (!docListeners.has(type)) docListeners.set(type, []);
        docListeners.get(type).push(fn);
      },
      getElementById(id) {
        if (!(id in els)) throw new Error('Unknown element: ' + id);
        return els[id];
      },
    };
    const windowObj = {
      location: {
        protocol: 'http:',
        hostname: '127.0.0.1',
        origin: baseUrl,
        href: `${baseUrl}/${locationSearch}`,
        search: locationSearch,
      },
      parent: {
        postMessage(msg) { parentMessages.push(msg); },
      },
      addEventListener() {},
      removeEventListener() {},
    };
    if (injectedSearch !== undefined) {
      windowObj.__ANTIGRAVITY_SIDECAR_SEARCH__ = injectedSearch;
    }

    const ctx = {
      window: windowObj,
      document: documentObj,
      Headers,
      URL,
      URLSearchParams,
      WeakMap,
      Set,
      Map,
      console,
      queueMicrotask,
      setTimeout,
      clearTimeout,
      fetch: fetchOverride || ((input, init) => fetch(typeof input === 'string' && input.startsWith('/') ? baseUrl + input : input, init)),
    };
    vm.runInNewContext(preloadCode, ctx);
    for (const fn of docListeners.get('DOMContentLoaded') || []) fn();
    vm.runInNewContext(inlineCode, ctx);
    if (windowObj.__reviewWorktreeDone) {
      await windowObj.__reviewWorktreeDone;
    }
    if (clickClose) {
      els.close.dispatch('click');
    }
    return {
      bodyPadding: documentObj.body.style.padding,
      parentMessages,
      statusText: els.status.textContent,
      errorHidden: els.error.hidden,
      errorText: els.error.textContent,
      closeHidden: els.close.hidden,
    };
  }

  const okUi = await runFrontend({
    locationSearch: `?token=${token}&url=${encodeURIComponent('review-worktree:ωW3')}`,
  });
  check(
    'frontend with real preload.js launches ?url= and closes auxiliary pane',
    okUi.bodyPadding === '0' &&
      okUi.errorHidden === true &&
      okUi.parentMessages.length === 1 &&
      okUi.parentMessages[0].type === 'toggle-aux-pane' &&
      okUi.parentMessages[0].payload?.open === false,
  );

  const blobUi = await runFrontend({
    locationSearch: '',
    injectedSearch: `token=${token}&url=${encodeURIComponent('review-worktree:CE')}`,
  });
  check(
    'frontend reads __ANTIGRAVITY_SIDECAR_SEARCH__ when location.search is empty',
    blobUi.errorHidden === true &&
      blobUi.parentMessages.length === 1 &&
      blobUi.parentMessages[0].payload?.open === false,
  );

  const nonStringUi = await runFrontend({
    locationSearch: `?token=${token}`,
    injectedSearch: { bad: true },
  });
  check(
    'frontend ignores non-string __ANTIGRAVITY_SIDECAR_SEARCH__ without throwing',
    nonStringUi.errorHidden === true && nonStringUi.closeHidden === false && nonStringUi.parentMessages.length === 0,
  );

  const errUi = await runFrontend({
    locationSearch: `?token=${token}&url=${encodeURIComponent('review-worktree:MISSING')}`,
    clickClose: true,
  });
  check(
    'frontend keeps pane open with diagnostic on failure and Close button closes pane',
    errUi.errorHidden === false &&
      errUi.errorText.includes('W9: directory does not exist') &&
      errUi.closeHidden === false &&
      errUi.parentMessages.length === 1 &&
      errUi.parentMessages[0].payload?.open === false,
  );

  const nonJsonUi = await runFrontend({
    locationSearch: `?token=${token}&url=${encodeURIComponent('review-worktree:CE')}`,
    fetchOverride: async () => ({ ok: true, status: 200, async json() { throw new Error('bad json'); } }),
  });
  const networkThrowUi = await runFrontend({
    locationSearch: `?token=${token}&url=${encodeURIComponent('review-worktree:CE')}`,
    fetchOverride: async () => { throw new Error('network down'); },
  });
  check(
    'frontend reports non-JSON HTTP responses and thrown network errors cleanly',
    nonJsonUi.errorHidden === false &&
      nonJsonUi.errorText.includes('HTTP 200') &&
      networkThrowUi.errorHidden === false &&
      networkThrowUi.errorText.includes('network down'),
  );

  process.env.REVIEW_WORKTREE_BIN = stubBin + '-missing';
  const enoentRes = await fetch(`${baseUrl}/open`, {
    method: 'POST',
    headers: authHeaders,
    body: JSON.stringify({ url: 'review-worktree:CE' }),
  });
  check(
    'missing review-worktree executable returns HTTP 500 ENOENT',
    enoentRes.status === 500 && ((await enoentRes.json()).error || '').includes('ENOENT'),
  );
} finally {
  await app.close();
}

console.log(JSON.stringify({ checks }));
"""


def write_stub_binary(path, log_path, started_fifo, release_fifo):
    script = f"""#!/usr/bin/env python3
import json, sys

args = sys.argv[1:]
with open({json.dumps(log_path)}, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(args, ensure_ascii=False) + "\\n")

target = args[-1] if args else ""
if "DEDUP" in target:
    with open({json.dumps(started_fifo)}, "w", encoding="utf-8") as fh:
        fh.write("started\\n")
    with open({json.dumps(release_fifo)}, "r", encoding="utf-8") as fh:
        fh.read()
    sys.exit(0)
if "EXIT2" in target:
    sys.stderr.write("review-worktree: Invalid worktree identifier\\n")
    sys.exit(2)
if "STDOUTERR" in target:
    sys.stdout.write("review-worktree: stdout diagnostic\\n")
    sys.exit(1)
if "MISSING" in target:
    sys.stderr.write("review-worktree: W9: directory does not exist\\n")
    sys.exit(1)
sys.exit(0)
"""
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(script)
    os.chmod(path, stat.S_IRWXU)


class Checker:
    def __init__(self):
        self.failures = 0

    def check(self, description, ok, detail=""):
        self.failures += not ok
        suffix = f" ({detail})" if detail else ""
        print(f"{'PASS' if ok else 'FAIL'} {description}{suffix}")


def check_manifests_and_install(c, tmpdir):
    c.check("Antigravity Sidecar SDK loader is installed", os.path.isfile(REAL_LOADER), REAL_LOADER)

    with open(os.path.join(PLUGIN_DIR, "plugin.json"), "r", encoding="utf-8") as fh:
        plugin = json.load(fh)
    c.check(
        "plugin.json name matches directory and is not disabled",
        plugin.get("name") == "review-worktree" and plugin.get("disabled") is not True,
    )

    with open(os.path.join(PLUGIN_DIR, "hooks.json"), "r", encoding="utf-8") as fh:
        hooks = json.load(fh)
    stop_handlers = hooks.get("review-worktree-footer-links", {}).get("Stop", [])
    hook_cmd = stop_handlers[0].get("command", "") if len(stop_handlers) == 1 else ""
    c.check(
        "plugin hooks.json registers Stop hook with --worktree-links",
        hook_cmd == "../../../hooks/stop-title-state.py --worktree-links",
        hook_cmd,
    )

    with open(os.path.join(PLUGIN_DIR, "rules", "AGENTS.md"), "r", encoding="utf-8") as fh:
        rules = fh.read()
    c.check(
        "rules/AGENTS.md skips subagents, has no frontmatter, and scopes top/NNNN to chat replies",
        not rules.startswith("---")
        and "(Ignore this section if you are a subagent.)" in rules
        and "[WORKTREE](review-worktree:WORKTREE)" in rules
        and "In chat replies to the user" in rules,
    )

    with open(os.path.join(SIDECAR_DIR, "sidecar.json"), "r", encoding="utf-8") as fh:
        sidecar = json.load(fh)
    views = sidecar.get("ui_config", {}).get("views", [])
    c.check(
        "sidecar.json claims review-worktree URL scheme on AUX_PANE",
        sidecar.get("has_web_ui") is True
        and len(views) == 1
        and views[0].get("entrypoint") == "SIDECAR_UI_ENTRYPOINT_AUX_PANE"
        and views[0].get("path") == "/"
        and views[0].get("url_schemes") == ["review-worktree"],
    )
    c.check(
        "tests/install-targets is empty so tests are excluded from ~/.gemini",
        os.path.getsize(os.path.join(TESTS_DIR, "install-targets")) == 0,
    )

    install_src = os.path.join(REPO_ROOT, "install")
    c.check("repository install script exists", os.path.isfile(install_src), install_src)
    if not os.path.isfile(install_src):
        return

    staged_repo = os.path.join(tmpdir, "repo")
    fake_home = os.path.join(tmpdir, "home")
    os.makedirs(os.path.join(staged_repo, "common-fabric", "system-prompts"), exist_ok=True)
    os.makedirs(fake_home, exist_ok=True)
    shutil.copy2(install_src, os.path.join(staged_repo, "install"))
    shutil.copy2(
        os.path.join(PROMPTS_DIR, "install-targets"),
        os.path.join(staged_repo, "common-fabric", "system-prompts", "install-targets"),
    )
    ignore_bytecode = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(
        GEMINI_DIR,
        os.path.join(staged_repo, "common-fabric", "system-prompts", "gemini"),
        ignore=ignore_bytecode,
    )
    shutil.copytree(
        os.path.join(PROMPTS_DIR, "hooks"),
        os.path.join(staged_repo, "common-fabric", "system-prompts", "hooks"),
        ignore=ignore_bytecode,
    )
    subprocess.run(["git", "-C", staged_repo, "init", "-q"], check=True)
    subprocess.run(["git", "-C", staged_repo, "add", "."], check=True)
    run = subprocess.run(
        [
            os.path.join(staged_repo, "install"),
            "common-fabric/system-prompts/gemini",
            "common-fabric/system-prompts/hooks",
        ],
        capture_output=True,
        text=True,
        env=dict(os.environ, HOME=fake_home),
    )
    c.check("install links gemini and hooks into HOME on same filesystem", run.returncode == 0, run.stderr.strip())
    installed_plugin = os.path.join(fake_home, ".gemini", "config", "plugins", "review-worktree")
    for rel in (
        "plugin.json",
        "hooks.json",
        "README.md",
        os.path.join("rules", "AGENTS.md"),
        os.path.join("sidecars", "launcher", "sidecar.json"),
        os.path.join("sidecars", "launcher", "main.mjs"),
    ):
        c.check(f"install links {rel}", os.path.isfile(os.path.join(installed_plugin, rel)))
    resolved_hook = os.path.normpath(os.path.join(installed_plugin, hook_cmd.split()[0]))
    c.check(
        "plugin hooks.json relative path resolves to installed stop-title-state.py",
        os.path.isfile(resolved_hook),
        resolved_hook,
    )
    c.check(
        "install excludes gemini/tests and __pycache__ from ~/.gemini",
        not os.path.exists(os.path.join(fake_home, ".gemini", "tests"))
        and not os.path.exists(os.path.join(fake_home, ".gemini", "hooks", "__pycache__")),
    )


def check_node_suite(c, tmpdir):
    if not os.path.isfile(REAL_LOADER):
        return
    suite_path = os.path.join(tmpdir, "suite.mjs")
    stub_bin = os.path.join(tmpdir, "stub-review-worktree")
    log_path = os.path.join(tmpdir, "calls.jsonl")
    started_fifo = os.path.join(tmpdir, "dedup.started")
    release_fifo = os.path.join(tmpdir, "dedup.release")
    symlink_main = os.path.join(tmpdir, "symlink-main.mjs")
    os.mkfifo(started_fifo)
    os.mkfifo(release_fifo)
    os.symlink(MAIN_MJS, symlink_main)
    write_stub_binary(stub_bin, log_path, started_fifo, release_fifo)
    with open(suite_path, "w", encoding="utf-8") as fh:
        fh.write(NODE_SUITE_MJS)

    run = subprocess.run(
        [
            "node",
            "--import",
            REAL_LOADER,
            suite_path,
            MAIN_MJS,
            stub_bin,
            started_fifo,
            release_fifo,
            symlink_main,
        ],
        capture_output=True,
        text=True,
    )
    if run.returncode != 0:
        c.check("Node suite runs cleanly", False, run.stderr.strip() or run.stdout.strip())
        return
    lines = [ln for ln in run.stdout.splitlines() if ln.startswith("{")]
    payload = json.loads(lines[-1])
    for item in payload["checks"]:
        c.check(item["name"], item["ok"], item["detail"])

    with open(log_path, "r", encoding="utf-8") as fh:
        calls = [json.loads(line) for line in fh if line.strip()]
    c.check(
        "stub review-worktree received deduplicated and valid calls only",
        calls
        == [
            ["--", "review-worktree:ℂW2"],
            ["--", "review-worktree:weird%25%3F%23id"],
            ["--", "review-worktree:DEDUP"],
            ["--", "review-worktree:EXIT2"],
            ["--", "review-worktree:STDOUTERR"],
            ["--", "review-worktree:ωW3"],
            ["--", "review-worktree:CE"],
            ["--", "review-worktree:MISSING"],
        ],
        str(calls),
    )

    cli_proc = subprocess.Popen(
        ["node", "--import", REAL_LOADER, symlink_main],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=dict(
            os.environ,
            ANTIGRAVITY_LS_ADDRESS="127.0.0.1:1",
            ANTIGRAVITY_CSRF_TOKEN="csrf-cli",
            ANTIGRAVITY_SIDECAR_WEB_PORT="0",
            ANTIGRAVITY_SIDECAR_UI_TOKEN="cli-token",
        ),
    )
    try:
        ready = cli_proc.stdout.readline().strip()
        c.check(
            "running main.mjs through a symlink starts the HTTP server",
            ready.startswith("[sidecar] listening on 127.0.0.1:"),
            ready,
        )
    finally:
        cli_proc.terminate()
        exit_rc = cli_proc.wait()
    c.check("SIGTERM shuts down main.mjs cleanly with exit status 0", exit_rc == 0, str(exit_rc))


def main():
    checker = Checker()
    with tempfile.TemporaryDirectory() as tmpdir:
        check_manifests_and_install(checker, tmpdir)
        check_node_suite(checker, tmpdir)
    sys.exit(1 if checker.failures else 0)


if __name__ == "__main__":
    main()
