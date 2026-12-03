import type { ApiContentBlock, ElementTable, EngineInterface, Register } from 'claude-code'

import type { Compactions } from '../types'
import { message } from './message.js'
import { mustRun } from './run.js'

// How many times the main conversation has been compacted, and the summary
// that stands in place of what the latest compaction replaced. The README
// describes what the band and the pane show.

const COMPACTIONS = { plugin: 'worktree-buttons', key: 'compactions' } as const

const PANE = 'compaction-summary'

// Reads a transcript, which holds a JSON object on each line, and prints the
// id and content of each summary, one JSON object to a line. The last line may
// be one the engine has not finished writing, and is skipped if it is not JSON
// yet; any other line that is not JSON is an error.
const SELECT_SUMMARIES = `[inputs] | (length - 1) as $last | to_entries[] | .key as $index
  | .value | try fromjson catch (if $index == $last then empty else error end)
  | select(type == "object" and .isCompactSummary == true)
  | {uuid, content: .message.content}`

type Summary = { uuid: string; text: string }

function joined(content: string | readonly ApiContentBlock[]) {
  return typeof content === 'string'
    ? content
    : content.flatMap(block => (block.type === 'text' && typeof block.text === 'string' ? [block.text] : [])).join('\n')
}

// The summaries in a transcript file. jq reads the file, as it can be larger
// than one read of `$.fs.read` takes.
async function summaries($: EngineInterface, transcriptPath: string): Promise<Summary[]> {
  if (transcriptPath === '' || !(await $.fs.exists(transcriptPath))) {
    return []
  }
  const stdout = await mustRun($, ['jq', '--compact-output', '--null-input', '--raw-input', SELECT_SUMMARIES, transcriptPath], '/')
  return stdout.split('\n').filter(line => line !== '').map(line => {
    const { uuid, content } = JSON.parse(line)
    return { uuid, text: joined(content) }
  })
}

async function compactions($: EngineInterface) {
  const { value = null } = await $.state.get(COMPACTIONS)
  return value
}

// The state's writers run one after another, so that none overwrites what
// another wrote while it worked.
let queue: Promise<void> = Promise.resolve()

function serially($: EngineInterface, work: (known: Compactions | null) => Promise<Compactions | null>) {
  const done = queue.then(async () => $.state.set(COMPACTIONS, await work(await compactions($))))
  queue = done.then(() => undefined, () => undefined)
  return done
}

// Counts the summaries the transcript file holds. A summary appended since,
// which the file may not hold yet, is kept, as the latest, unless the
// transcript is a new one.
export function readCompactions($: EngineInterface, { transcriptPath, isNew = false }: { transcriptPath?: string; isNew?: boolean } = {}) {
  return serially($, async known => {
    try {
      const found = await summaries($, transcriptPath ?? (await $.session.info()).transcriptPath)
      const kept = !isNew && known?.kind === 'counted' ? known : null
      const appended = kept?.uuids.filter(uuid => !found.some(row => row.uuid === uuid)) ?? []
      return {
        kind: 'counted',
        uuids: [...found.map(({ uuid }) => uuid), ...appended],
        latest: kept !== null && appended.length > 0 ? kept.latest : (found.at(-1)?.text ?? ''),
      }
    } catch (error) {
      return { kind: 'error', text: message(error) }
    }
  })
}

// Counts a summary the engine has appended. After an error, the count is not
// known, and the error stays.
function append($: EngineInterface, { uuid, text }: Summary) {
  return serially($, async known => {
    if (known?.kind === 'error' || known?.uuids.includes(uuid)) {
      return known
    }
    return { kind: 'counted', uuids: [...(known?.uuids ?? []), uuid], latest: text }
  })
}

// Markdown draws no control characters but tabs and newlines.
function drawable(text: string) {
  return text.replace(/[^\P{Cc}\n\t]/gu, ' ')
}

// The line under the context gauge, once the conversation has been compacted,
// and whether it is an error.
export async function compactionRow($: EngineInterface, { Button, Text }: Pick<ElementTable, 'Button' | 'Text'>) {
  const known = await compactions($)
  if (known === null || (known.kind === 'counted' && known.uuids.length === 0)) {
    return { row: null, isError: false }
  }
  if (known.kind === 'error') {
    return { row: <Text dimColor wrap="truncate-end">{`compactions: ERROR: ${known.text}`}</Text>, isError: true }
  }
  // One button holds both texts, so that the button's padding is the same on
  // either side of them. No-break spaces keep them on one line.
  const row = (
    <Button key="VIEW SUMMARY" plain dimColor onPress={() => $.ui.open({ id: PANE, title: 'Latest compaction summary' })}>
      <Text size="caption">{`round ${known.uuids.length + 1}   VIEW SUMMARY`}</Text>
    </Button>
  )
  return { row, isError: false }
}

export const registerCompactions: Register = on => {
  on('session.append', { door: 'compaction' }, async ($, e, next) => {
    const stored = await next(e)
    // The summary is the one user row of the main conversation's compaction.
    if (e.agentId === undefined && stored.deny === undefined && stored.message.type === 'user') {
      await append($, { uuid: stored.uuid, text: joined(stored.message.content) })
    }
    return stored
  })
  // A /clear, a resume, or a fork carries on in another transcript, with no
  // session.start.
  on('classic.SessionStart', async ($, e, next) => {
    if (e.source === 'clear' || e.source === 'resume' || e.source === 'fork') {
      await readCompactions($, { transcriptPath: e.transcript_path, isNew: true })
    }
    return next(e)
  })
  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Markdown, Text } = $.ui.resolve(e)
    const known = await compactions($)
    return known?.kind === 'counted' && known.uuids.length > 0
      ? <Markdown text={drawable(known.latest)} />
      : <Text dimColor>The conversation has not been compacted.</Text>
  })
}
