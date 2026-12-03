import { expect, mock, test } from 'claude-code/testing'
import type { Engine, MockClock } from 'claude-code/testing'
import type { On, SessionAppendMessage } from 'claude-code'

const BAND = {
  plugin: 'worktree-buttons',
  component: 'AbovePrompt',
  requestId: 'above-prompt',
  props: {
    hasSurvey: false,
    isCollapsed: false,
    isWorking: false,
    maxRows: 10,
    bodyColumns: 80,
    scroll: { offset: 0, bodyRows: 10 },
    view: {},
  },
} as const

const PANE = {
  plugin: 'worktree-buttons',
  component: 'Pane',
  requestId: 'compaction-summary',
  props: {
    title: 'Latest compaction summary',
    isFocused: false,
    bodyColumns: 80,
    placement: 'dock',
    scroll: { offset: 0, bodyRows: 10 },
    view: {},
  },
} as const

const SURFACES = ['terminal', 'desktop'] as const

const TRANSCRIPT = '/home/hixie/.claude/projects/p/s.jsonl'

// A transcript file's line for a compaction's summary.
function summaryLine(uuid: string, content: unknown) {
  return JSON.stringify({ type: 'user', isCompactSummary: true, isVisibleInTranscriptOnly: true, uuid, message: { role: 'user', content } })
}

function file(...lines: string[]) {
  return lines.map(line => `${line}\n`).join('')
}

type World = {
  // The transcript files that exist, by path.
  files: Map<string, string>
  transcriptPath: string
  // Why the session's details cannot be read, or jq's error.
  fails?: string
  jqFails?: string
  opened: string[]
  // When set, jq answers only once the test moves this clock on by a
  // millisecond.
  clock?: MockClock
}

// Stands in for the engine, in a session the desktop app did not start, so that
// the band has no worktree buttons, and with no figures for the context window.
function host(on: On, transcript?: string) {
  const world: World = { files: new Map(transcript === undefined ? [] : [[TRANSCRIPT, transcript]]), transcriptPath: TRANSCRIPT, opened: [] }
  on('env.get', (_, e) => ({ value: e.name === 'HOME' ? '/home/hixie' : undefined }))
  on('session.messages', () => ({ value: [] }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('classic.SessionStart', () => ({}))
  on('session.usage', () => ({ value: { startedAt: 0, rateLimits: [], context: { window: 200_000 } } }))
  on('agent.list', () => ({ value: [] }))
  on('session.info', () => (world.fails === undefined ? { value: { transcriptPath: world.transcriptPath } } : { deny: world.fails }))
  on('fs.exists', (_, e) => ({ value: world.files.has(e.path) }))
  // Does what the mod's jq program does: prints the id and content of each line
  // whose object has the flag, skipping a last line that is not JSON yet, and
  // fails at any other line that is not JSON.
  on('process.spawn', async function* (_, { argv }) {
    const [command, path = '', ...options] = [argv[0], argv.at(-1), ...argv.slice(1, -2)]
    expect([command, ...options]).toEqual(['jq', '--compact-output', '--null-input', '--raw-input'])
    expect(argv.at(-2)).toContain('.isCompactSummary == true')
    await world.clock?.sleep(1)
    if (world.jqFails !== undefined) {
      yield { stream: 'stderr' as const, text: world.jqFails }
      return { value: { code: 2, signal: null } }
    }
    const lines = (world.files.get(path) ?? '').replace(/\n$/u, '').split('\n').filter((line, index, all) => line !== '' || all.length > 1)
    const found: string[] = []
    for (const [index, line] of lines.entries()) {
      let row
      try {
        row = JSON.parse(line)
      } catch {
        if (index === lines.length - 1) {
          break
        }
        yield { stream: 'stderr' as const, text: `jq: error (at ${path}:${index + 1}): Unfinished JSON term` }
        return { value: { code: 5, signal: null } }
      }
      if (typeof row === 'object' && row !== null && row.isCompactSummary === true) {
        found.push(JSON.stringify({ uuid: row.uuid, content: row.message.content }))
      }
    }
    if (found.length > 0) {
      yield { stream: 'stdout' as const, text: file(...found) }
    }
    return { value: { code: 0, signal: null } }
  })
  on('ui.open', (_, e) => {
    world.opened.push(`${e.id}: ${e.title}`)
    return { value: { isPlaced: true } }
  })
  on('ui.render', { component: 'AbovePrompt', plugin: 'worktree-buttons' }, ($, e) => {
    const { Text } = $.ui.resolve(e)
    return <Text>engine</Text>
  })
  return world
}

async function start($: Engine) {
  await $.session.start({ cwd: '/', surface: null, isInteractive: false })
}

// What the band shows: its buttons and its texts, apart from the texts that
// label the buttons.
async function band($: Engine, surface: (typeof SURFACES)[number] = 'desktop') {
  const ui = await $.ui.mount({ ...BAND, surface })
  const buttons = (await ui.findAll({ type: 'Button' })).map(({ text }) => text)
  const texts = (await ui.findAll({ type: 'Text' })).map(({ text }) => text).filter(text => !buttons.includes(text))
  await ui.unmount()
  return { buttons, texts }
}

// The band's buttons and texts together.
async function rounds($: Engine) {
  const { buttons, texts } = await band($)
  return [...buttons, ...texts]
}

// The button that shows the round, and opens the summary.
function round(n: number) {
  return `round\u00A0${n}\u00A0\u00A0\u00A0VIEW\u00A0SUMMARY`
}

// The markdown the summary pane draws, or its text when it draws none.
async function pane($: Engine) {
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  const markdown = await ui.find({ type: 'Markdown' })
  const text = (await ui.findAll({ type: 'Text' })).map(found => found.text).join('')
  await ui.unmount()
  return markdown === undefined ? text : String(markdown.props.text)
}

async function append($: Engine, uuid: string, message: SessionAppendMessage, changes: { door?: 'compaction' | 'prompt'; agentId?: string } = {}) {
  await $.session.append({ message, door: 'compaction', origin: { kind: 'engine' }, uuid, ...changes })
}

const summary = (text: string): SessionAppendMessage => ({ type: 'user', role: 'user', content: [{ type: 'text', text }] })
const boundary: SessionAppendMessage = { type: 'system', name: 'compact_boundary', content: [] }

test('a conversation that was never compacted shows no round', async ($, on) => {
  const world = host(on, file(JSON.stringify({ type: 'user', uuid: 'a', message: { role: 'user', content: 'hello' } })))
  await start($)

  for (const surface of SURFACES) {
    expect(await band($, surface)).toEqual({ buttons: [], texts: ['engine'] })
  }
  expect(await pane($)).toBe('The conversation has not been compacted.')

  // Nor does a session whose transcript has not been written yet, or that
  // keeps none.
  world.files.clear()
  await start($)
  expect(await rounds($)).toEqual(['engine'])
  world.transcriptPath = ''
  await start($)
  expect(await rounds($)).toEqual(['engine'])
})

test('the round counts the summaries in the transcript, and the button shows the latest', async ($, on) => {
  const world = host(on, file(
    JSON.stringify({ type: 'user', uuid: 'a', message: { role: 'user', content: 'first' } }),
    summaryLine('s1', 'Summary one'),
    // A tool's output that quotes a summary's line is not a summary.
    JSON.stringify({ type: 'user', uuid: 'b', message: { role: 'user', content: [{ type: 'tool_result', content: summaryLine('s0', 'quoted') }] } }),
    // Nor is an object below the top level that has the flag.
    JSON.stringify({ type: 'attachment', uuid: 'c', attachment: { isCompactSummary: true } }),
    JSON.stringify({ type: 'system', subtype: 'compact_boundary', uuid: 'd' }),
    summaryLine('s2', [{ type: 'text', text: '# Summary two' }, { type: 'image' }, { type: 'text', text: 'with\u0007 a bell' }]),
  ))
  await start($)

  for (const surface of SURFACES) {
    expect(await band($, surface)).toEqual({ buttons: [round(3)], texts: [] })
  }
  const ui = await $.ui.mount({ ...BAND, surface: 'desktop' })
  await ui.press({ key: 'VIEW SUMMARY' })
  await ui.unmount()
  expect(world.opened).toEqual(['compaction-summary: Latest compaction summary'])
  expect(await pane($)).toBe('# Summary two\nwith  a bell')
})

test('a compaction during the session adds a round and replaces the summary', async ($, on) => {
  host(on, file(summaryLine('s1', 'Summary one')))
  await start($)
  expect(await rounds($)).toEqual([round(2)])

  await append($, 'b2', boundary)
  await append($, 's2', summary('Summary two'))
  expect(await rounds($)).toEqual([round(3)])
  expect(await pane($)).toBe('Summary two')

  // A subagent's compaction, a row that came by another door, and a summary
  // already counted add no round.
  await append($, 's3', summary('Agent summary'), { agentId: 'a1' })
  await append($, 'p1', summary('A prompt'), { door: 'prompt' })
  await append($, 's2', summary('Summary two'))
  expect(await rounds($)).toEqual([round(3)])
  expect(await pane($)).toBe('Summary two')

  // Reading the file again, as a reload of the mod does, keeps the summary the
  // file does not hold yet.
  await start($)
  expect(await rounds($)).toEqual([round(3)])
  expect(await pane($)).toBe('Summary two')
})

test('a summary appended while the transcript is read is counted after it', async ($, on) => {
  const world = host(on, file(summaryLine('s1', 'Summary one')))
  const clock = mock.clock(on)
  world.clock = clock
  const reading = start($)
  await clock.settle()
  const appending = append($, 's2', summary('Summary two'))
  await clock.advance(1)
  await Promise.all([reading, appending])
  expect(await rounds($)).toEqual([round(3)])
  expect(await pane($)).toBe('Summary two')
})

test('a summary line the engine has not finished writing is not counted yet', async ($, on) => {
  const world = host(on, `${file(summaryLine('s1', 'Summary one'))}${summaryLine('s2', 'Summary two').slice(0, 60)}`)
  await start($)
  expect(await rounds($)).toEqual([round(2)])
  expect(await pane($)).toBe('Summary one')

  // Anywhere but at the end, a line that is not JSON is an error.
  world.files.set(TRANSCRIPT, file(summaryLine('s1', 'Summary one').slice(0, 60), summaryLine('s2', 'Summary two')))
  await start($)
  expect(await rounds($)).toEqual([expect.stringMatching(/^compactions: ERROR: /u)])
})

test('a /clear, a resume, or a fork reads the new transcript afresh', async ($, on) => {
  const world = host(on, file(summaryLine('s1', 'Summary one')))
  await start($)
  await append($, 's2', summary('Summary two'))
  expect(await rounds($)).toEqual([round(3)])

  const other = '/home/hixie/.claude/projects/p/t.jsonl'
  world.files.set(other, file(summaryLine('t1', 'Other summary')))
  await $.classic.SessionStart({ source: 'resume', transcript_path: other })
  expect(await rounds($)).toEqual([round(2)])
  expect(await pane($)).toBe('Other summary')

  await $.classic.SessionStart({ source: 'clear', transcript_path: '/home/hixie/.claude/projects/p/u.jsonl' })
  expect(await band($)).toEqual({ buttons: [], texts: ['engine'] })
  expect(await pane($)).toBe('The conversation has not been compacted.')

  await $.classic.SessionStart({ source: 'fork', transcript_path: TRANSCRIPT })
  expect(await rounds($)).toEqual([round(2)])
  expect(await pane($)).toBe('Summary one')

  // A compaction carries on in the same transcript, whose summary the append
  // counts.
  await $.classic.SessionStart({ source: 'compact', transcript_path: other })
  expect(await pane($)).toBe('Summary one')
})

test('a transcript that cannot be read is reported, and the count stays unknown', async ($, on) => {
  const world = host(on, file(summaryLine('s1', 'Summary one')))
  world.fails = 'no session'
  await start($)
  expect(await band($)).toEqual({ buttons: [], texts: [expect.stringMatching(/^compactions: ERROR: .*no session/u)] })
  await append($, 's2', summary('Summary two'))
  expect(await rounds($)).toEqual([expect.stringMatching(/^compactions: ERROR: .*no session/u)])

  world.fails = undefined
  world.jqFails = 'jq: error: Could not open s.jsonl: Permission denied'
  await start($)
  expect(await rounds($)).toEqual(['compactions: ERROR: jq --compact-output: jq: error: Could not open s.jsonl: Permission denied'])

  world.jqFails = undefined
  await start($)
  expect(await rounds($)).toEqual([round(2)])
})
