/**
 * Local Node HTTP server for the Review Worktree Antigravity plugin.
 *
 * Handles `review-worktree:` URLs routed to the plugin's side-panel view.
 * Runs `~/.local/bin/review-worktree` and closes the side panel when the
 * command exits with status `0`.
 */
import { execFile } from 'node:child_process';
import { realpathSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { Response, SidecarApp } from 'sidecar_sdk';

const MAX_URL_LENGTH = 512;
const DISALLOWED_CHARS_RE = /[\x00-\x20\x7f-\x9f\ufeff\s]/;

export function parseReviewTarget(raw) {
  if (!raw || typeof raw !== 'string' || raw.length > MAX_URL_LENGTH || DISALLOWED_CHARS_RE.test(raw)) {
    return { error: 'Expected a valid review-worktree:TARGET URL.' };
  }
  const match = /^review-worktree:([^?#]*)/i.exec(raw);
  if (!match) {
    return { error: 'Unsupported URL scheme; expected review-worktree:TARGET.' };
  }
  const rawPath = match[1];
  if (rawPath.startsWith('//') && !rawPath.startsWith('///')) {
    return { error: 'Unsupported URL authority; write review-worktree:TARGET.' };
  }
  const trimmedRaw = (rawPath.startsWith('///') ? rawPath.slice(3) : rawPath).replace(/\/$/, '');
  let target;
  try {
    target = decodeURIComponent(trimmedRaw);
  } catch {
    return { error: 'Malformed percent-encoding in URL.' };
  }
  if (
    DISALLOWED_CHARS_RE.test(target) ||
    !target.split('/').every((part) => part && part !== '.' && part !== '..')
  ) {
    return { error: 'Invalid worktree target.' };
  }
  return { target };
}

export function validateReviewUrl(raw) {
  return parseReviewTarget(raw).error || null;
}

export function reviewWorktreeExecutable(env = process.env) {
  return env.REVIEW_WORKTREE_BIN || join(env.HOME || homedir(), '.local', 'bin', 'review-worktree');
}

function jsonError(error, status) {
  return new Response(JSON.stringify({ ok: false, error }), {
    status,
    contentType: 'application/json; charset=utf-8',
  });
}

function runReviewWorktree(target) {
  const encoded = target.replace(/[%?#]/g, encodeURIComponent);
  return new Promise((resolve) => {
    execFile(
      reviewWorktreeExecutable(),
      ['--', `review-worktree:${encoded}`],
      { encoding: 'utf-8' },
      (err, stdout, stderr) => {
        if (!err) {
          resolve({ ok: true });
          return;
        }
        const detail = (stderr || stdout || '').trim() || err.message || 'review-worktree failed.';
        resolve(jsonError(detail, err.code === 2 ? 400 : 500));
      },
    );
  });
}

export const PAGE_HTML = `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Review Worktree</title>
  <style>
    :root { color-scheme: light dark; }
    main {
      padding: 16px;
      font: 13px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }
    .status {
      color: var(--muted-foreground, #767676);
      margin: 0 0 12px;
    }
    .error {
      color: var(--error, #c93b3b);
      background: var(--card, rgba(127, 127, 127, 0.12));
      border: 1px solid var(--border, rgba(127, 127, 127, 0.3));
      border-radius: 6px;
      padding: 8px 10px;
      margin: 0 0 12px;
      white-space: pre-wrap;
      word-break: break-word;
    }
    button {
      padding: 6px 12px;
      border-radius: 6px;
      border: 1px solid var(--border, rgba(127, 127, 127, 0.35));
      background: var(--secondary, rgba(127, 127, 127, 0.14));
      color: inherit;
      font: inherit;
      cursor: pointer;
    }
  </style>
  <script src="/preload.js"></script>
</head>
<body>
  <main>
    <p id="status" class="status"></p>
    <div id="error" class="error" hidden></div>
    <button id="close" type="button" hidden>Close</button>
  </main>
  <script>
    (function () {
      const statusEl = document.getElementById('status');
      const errorEl = document.getElementById('error');
      const closeEl = document.getElementById('close');

      function closePane() {
        window.sidecar?.ui?.toggleAuxPane?.({ open: false });
      }

      function showError(message) {
        statusEl.textContent = '';
        errorEl.textContent = message;
        errorEl.hidden = false;
        closeEl.hidden = false;
      }

      async function openUrl(url) {
        errorEl.hidden = true;
        closeEl.hidden = true;
        statusEl.textContent = 'Opening in iTerm2…';
        try {
          const fetcher = window.sidecar?.fetch ?? fetch;
          const res = await fetcher('/open', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ url }),
          });
          const body = await res.json().catch(() => null);
          if (!res.ok || body?.ok !== true) {
            showError(body?.error || ('Unexpected response from Review Worktree server (HTTP ' + res.status + ').'));
            return;
          }
          statusEl.textContent = '';
          closePane();
        } catch (err) {
          showError(err?.message || String(err));
        }
      }

      closeEl.addEventListener('click', closePane);

      const raw = typeof window.__ANTIGRAVITY_SIDECAR_SEARCH__ === 'string' && window.__ANTIGRAVITY_SIDECAR_SEARCH__
        ? window.__ANTIGRAVITY_SIDECAR_SEARCH__
        : (window.location.search || '');
      const initialUrl = new URLSearchParams(raw).get('url');
      if (initialUrl) {
        window.__reviewWorktreeDone = openUrl(initialUrl);
      } else {
        statusEl.textContent = 'Click a review-worktree: link in an agent reply to open that checkout or topic in iTerm2.';
        closeEl.hidden = false;
      }
    })();
  </script>
</body>
</html>
`;

export function createApp() {
  if (!process.env.ANTIGRAVITY_SIDECAR_UI_TOKEN) {
    throw new Error('Missing required environment variable ANTIGRAVITY_SIDECAR_UI_TOKEN.');
  }
  const app = new SidecarApp();
  const inFlight = new Map();
  app.page('/', () => new Response(PAGE_HTML, { contentType: 'text/html; charset=utf-8' }));
  app.api('/open', (data) => {
    const parsed = parseReviewTarget(data?.url);
    if (parsed.error) {
      return jsonError(parsed.error, 400);
    }
    const { target } = parsed;
    let pending = inFlight.get(target);
    if (!pending) {
      pending = runReviewWorktree(target).finally(() => inFlight.delete(target));
      inFlight.set(target, pending);
    }
    return pending;
  });
  return app;
}

export function isMainModule(argv1 = process.argv[1]) {
  try {
    return realpathSync(fileURLToPath(import.meta.url)) === realpathSync(argv1);
  } catch {
    return false;
  }
}

if (isMainModule()) {
  const app = createApp();
  app.run();
  process.once('SIGTERM', () => {
    app.close().then(() => process.exit(0));
  });
}
