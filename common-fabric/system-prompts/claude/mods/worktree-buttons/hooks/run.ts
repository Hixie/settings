import type { EngineInterface } from 'claude-code'

// Runs a command to its end, with no time limit: a command may wait on the
// pull request table's lock, or on the person allowing iterm-run's first
// Apple Event to iTerm2. A command runs in `/` unless it is given a folder, so
// it does not depend on the session's working directory, which may be a
// worktree that has since been deleted.
export async function run($: EngineInterface, argv: readonly string[], cwd = '/') {
  const child = $.process.spawn({ argv, cwd })
  let stdout = ''
  let stderr = ''
  for await (const { stream, text } of child) {
    if (stream === 'stdout') {
      stdout += text
    } else {
      stderr += text
    }
  }
  const { code, signal } = await child.result
  return { code, signal, stdout: stdout.replace(/\n$/, ''), stderr: stderr.trim() }
}

export function failure(argv: readonly string[], { code, signal, stderr }: Awaited<ReturnType<typeof run>>) {
  return new Error(`${argv.slice(0, 2).join(' ')}: ${stderr || signal || `exit ${code}`}`)
}

export async function mustRun($: EngineInterface, argv: readonly string[], cwd: string) {
  const result = await run($, argv, cwd)
  if (result.code !== 0) {
    throw failure(argv, result)
  }
  return result.stdout
}
