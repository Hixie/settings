import { expect, mock, test } from 'claude-code/testing'
import type { Engine, MockClock } from 'claude-code/testing'
import type { AgentInfo, ContextCategory, On, SessionContextBreakdown } from 'claude-code'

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

const DRAWN = ['desktop', 'vscode', 'mobile'] as const

function row(name: string, tokens: number, color: string, kind: ContextCategory['kind'] = 'used'): ContextCategory {
  return { name, tokens, color, kind, isDeferred: kind === 'deferred' }
}

// A breakdown of a window of 200k tokens, compacted at 167k.
function breakdown(messages: number, changes: Partial<SessionContextBreakdown> = {}): SessionContextBreakdown {
  return {
    categories: [
      row('System prompt', 4_000, 'promptBorder'),
      row('Tools on demand', 19_000, 'inactive', 'deferred'),
      row('Memory files', 10_000, 'claude'),
      row('Messages', messages, 'purple_FOR_SUBAGENTS_ONLY'),
      row('Autocompact buffer', 33_000, 'inactive', 'buffer'),
      row('Free space', Math.max(0, 153_000 - messages), 'promptBorder', 'free'),
    ],
    totalTokens: 14_000 + messages,
    maxTokens: 200_000,
    rawMaxTokens: 200_000,
    autocompactSource: 'auto',
    percentage: 0,
    gridRows: [],
    model: 'claude-opus-5-5',
    memoryFiles: [{ path: '/home/hixie/CLAUDE.md', type: 'User', tokens: 10_000 }],
    mcpTools: [
      { name: 'mcp__ci__a', serverName: 'ci', tokens: 600, isLoaded: true },
      { name: 'mcp__ci__b', serverName: 'ci', tokens: 500, isLoaded: true },
      { name: 'mcp__ci__c', serverName: 'ci', tokens: 90_000, isLoaded: false },
    ],
    agents: [],
    autoCompactThreshold: 167_000,
    isAutoCompactEnabled: true,
    apiUsage: null,
    ...changes,
  }
}

function agent(id: string, tokenCount: number, changes: Partial<AgentInfo> = {}): AgentInfo {
  return {
    id,
    description: `Task ${id}`,
    type: 'Explore',
    status: 'running',
    kind: 'local_agent',
    taskStatus: 'running',
    label: `Task ${id}`,
    startTime: 0,
    cwd: '/',
    tokenCount,
    contextWindowSize: 200_000,
    tokenSamples: [],
    hasRow: true,
    ...changes,
  }
}

type World = {
  // Null before the engine has a breakdown.
  breakdown: SessionContextBreakdown | null
  window: number
  agents: AgentInfo[]
  fails?: string
  asked: unknown[]
  // What happens while a command, an agent's report, or a measurement is under
  // way.
  during?: () => void
  // When set, the figures are answered only once the test moves this clock on
  // by a millisecond.
  clock?: MockClock
}

// Stands in for the engine, in a session the desktop app did not start, so that
// the band has no worktree buttons.
function host(on: On, changes: Partial<World> = {}) {
  const world: World = { breakdown: breakdown(0), window: 200_000, agents: [], asked: [], ...changes }
  on('env.get', (_, e) => ({ value: e.name === 'HOME' ? '/home/hixie' : undefined }))
  on('session.messages', () => ({ value: [] }))
  // A session that keeps no transcript, and so has had no compactions.
  on('session.info', () => ({ value: { transcriptPath: '' } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.measure', (_, e) => {
    world.during?.()
    return { changed: e.changed }
  })
  on('turn.start', (_, e) => ({ turnId: e.turnId }))
  on('turn.complete', (_, e) => ({ text: e.answer }))
  on('command.run', () => {
    world.during?.()
    return { text: '' }
  })
  on('turn.step', async function* (_, e) {
    return { turnId: e.turnId, index: e.index, answer: 'ok', toolUses: [], stopReason: 'end_turn' as const, usage: null }
  })
  on('agent.report', (_, e) => {
    world.during?.()
    return { text: e.text }
  })
  on('session.usage', async (_, e) => {
    world.asked.push(e.breakdown)
    const read = world.breakdown
    await world.clock?.sleep(1)
    if (world.fails !== undefined) {
      return { deny: world.fails }
    }
    return { value: { startedAt: 0, rateLimits: [], context: { window: world.window, ...(read === null ? {} : { breakdown: read }) } } }
  })
  on('agent.list', () => ({ value: world.agents }))
  on('ui.render', { component: 'AbovePrompt', plugin: 'worktree-buttons' }, ($, e) => {
    const { Text } = $.ui.resolve(e)
    return <Text>engine</Text>
  })
  return world
}

async function start($: Engine) {
  await $.session.start({ cwd: '/', surface: null, isInteractive: false })
}

// The text the band shows, and the drawing in it, if any.
async function band($: Engine, surface: 'terminal' | (typeof DRAWN)[number] = 'desktop') {
  const ui = await $.ui.mount({ ...BAND, surface })
  const texts = (await ui.findAll({ type: 'Text' })).map(({ text, props }) => ({ text, color: props.color }))
  const svg = await ui.find({ type: 'Svg' })
  await ui.unmount()
  return { texts, source: String(svg?.props.source ?? ''), props: svg?.props }
}

// The room left, as the gauge shows it beside the drawing, with its color.
async function label($: Engine) {
  const [{ text, color } = { text: undefined, color: undefined }] = (await band($)).texts
  return { text, color }
}

// The tooltip that covers the drawing, as it is read.
async function tooltip($: Engine) {
  const { source } = await band($)
  const [, text = ''] = /<title>([^<]*)<\/title>/u.exec(source) ?? []
  return text.replaceAll('&lt;', '<').replaceAll('&gt;', '>').replaceAll('&amp;', '&')
}

const step = async ($: Engine, agentId?: string) => {
  for await (const _ of $.turn.step({ turnId: 't', index: 0, model: 'm', messageCount: 1, ...(agentId === undefined ? {} : { agentId }) })) {
    // Only the end of the stream matters.
  }
}

const GREEN = '#2e9e5b'
const AMBER = '#c98500'
const RED = '#e5484d'

test('the bar shows what is used, then free, then kept, each with its own tooltip', async ($, on) => {
  const world = host(on, { breakdown: breakdown(26_000) })
  await start($)

  for (const surface of DRAWN) {
    const { texts, source, props } = await band($, surface)
    expect(texts).toEqual([{ text: '127k left', color: 'success' }])
    const inBar = source.slice(source.indexOf('<g clip-path'))
    const rows = [...inBar.matchAll(/<rect x="([^"]*)" [^>]*width="([^"]*)" [^>]*fill="([^"]*)"(?: fill-opacity="([^"]*)")?><title>([^\n]*)\n/gu)]
    expect(rows.map(([, x, width, fill, opacity = '1', title]) => [x, width, fill, opacity, title])).toEqual([
      ['0.00', '1.92', '#9aa0aa', '1', 'System prompt: 4k (2%)'],
      ['1.92', '4.80', '#d97757', '1', 'Memory files: 10k (5%)'],
      ['6.72', '12.48', '#827dbd', '1', 'Messages: 26k (13%)'],
      ['19.20', '60.96', '#808080', '0.25', 'Free space: 127k (64%)'],
      ['80.16', '15.84', '#808080', '0.6', 'Autocompact buffer: 33k (17%)'],
    ])
    expect(props).toMatchObject({ width: 96, height: 18, isInteractive: true, alt: 'context 24% full, 127k left' })
  }
  expect(await label($)).toEqual({ text: '127k left', color: 'success' })
  // The breakdown that costs no request.
  expect(new Set(world.asked)).toEqual(new Set(['summary']))
})

test('a terminal, which draws no pictures, shows a summary', async ($, on) => {
  const world = host(on, { breakdown: breakdown(26_000) })
  await start($)
  expect(await band($, 'terminal')).toEqual({ texts: [{ text: 'context 24% full, 127k left', color: 'success' }], source: '', props: undefined })

  world.breakdown = breakdown(140_000)
  await step($)
  expect((await band($, 'terminal')).texts).toEqual([{ text: 'context 92% full, 13k left', color: 'error' }])
})

test('a row whose color the mod does not know is still drawn', async ($, on) => {
  host(on, { breakdown: breakdown(0, { categories: [row('Novelty', 5_000, 'chartreuse'), row('Free space', 195_000, 'promptBorder', 'free')] }) })
  await start($)

  expect((await band($)).source).toContain('fill="#c46686"><title>Novelty: 5k (3%)')
})

test('the color of the room left turns as compaction nears', async ($, on) => {
  const world = host(on)
  const at = async (used: number, changes: Partial<SessionContextBreakdown> = {}) => {
    world.breakdown = breakdown(used - 14_000, changes)
    await start($)
    return label($)
  }
  expect(await at(100_000)).toEqual({ text: '67k left', color: 'success' })
  expect(await at(101_000)).toEqual({ text: '66k left', color: 'warning' })
  expect(await at(141_000)).toEqual({ text: '26k left', color: 'warning' })
  expect(await at(142_000)).toEqual({ text: '25k left', color: 'error' })
  expect(await at(166_400)).toEqual({ text: '600 left', color: 'error' })
  expect(await at(180_000)).toEqual({ text: '0 left', color: 'error' })
  // Without automatic compaction, the window is what runs out.
  expect(await at(142_000, { autoCompactThreshold: undefined })).toEqual({ text: '58k left', color: 'warning' })
  expect(await at(14_000, { rawMaxTokens: 2_500_000, autoCompactThreshold: 2_464_000 })).toEqual({ text: '2.45M left', color: 'success' })
})

test('each running agent has a column, as tall as its window is full', async ($, on) => {
  host(on, {
    agents: [
      agent('a', 50_000),
      agent('b', 130_000, { status: 'waiting' }),
      agent('c', 250_000),
      agent('d', 5_000, { contextWindowSize: undefined, description: 'Tom &\u001b<\uFFFEJerry\uD83D>' }),
      agent('e', 199_000, { status: 'completed' }),
      agent('f', 199_000, { status: 'failed' }),
      agent('g', 199_000, { status: 'killed' }),
      agent('h', 1_000, { status: 'idle' }),
      agent('i', 600, { status: 'pending' }),
    ],
  })
  await start($)

  const { source, props } = await band($)
  const columns = [...source.matchAll(/<g><title>([^<]*)<\/title><rect [^>]*\/><rect x="([^"]*)" y="([^"]*)" [^>]*height="([^"]*)" fill="([^"]*)"\/><\/g>/gu)]
  expect(columns.map(([, ...parts]) => parts)).toEqual([
    ['Task c: 250k (125%)', '100', '3.00', '12.00', RED],
    ['Task b: 130k (65%)', '106', '7.20', '7.80', AMBER],
    ['Task a: 50k (25%)', '112', '12.00', '3.00', GREEN],
    ['Task h: 1k (1%)', '118', '14.94', '0.06', GREEN],
    ['Task i: 600 (0%)', '124', '14.96', '0.04', GREEN],
    ['Tom &amp; &lt; Jerry &gt;: 5k', '130', '15.00', '0.00', GREEN],
  ])
  expect(props?.width).toBe(136)
  const lines = (await tooltip($)).split('\n')
  expect(lines.filter(line => /^(?:Task|Tom)/u.test(line))).toEqual(['Task c: 250k (125%)', 'Task b: 130k (65%)', 'Task a: 50k (25%)', 'Task h: 1k (1%)', 'Task i: 600 (0%)', 'Tom & < Jerry >: 5k'])
})

test('only the fullest agents have columns, however many there are', async ($, on) => {
  host(on, { agents: Array.from({ length: 300 }, (_, index) => agent(`${index}`, index * 100, { description: `Task ${index} ${'x'.repeat(5_000)}` })) })
  await start($)

  const { source, props } = await band($)
  expect([...source.matchAll(/<g><title>Task (\d+)/gu)].map(([, id]) => id)).toEqual(['299', '298', '297', '296', '295', '294', '293', '292', '291', '290'])
  expect(props?.width).toBe(160)
  expect((await tooltip($)).split('\n').filter(line => /agents$/u.test(line))).toEqual(['and 290 more agents'])
})

test('a reading that arrives after a newer one changes nothing', async ($, on) => {
  const world = host(on)
  const clock = mock.clock(on)
  await start($)
  expect((await label($)).text).toBe('153k left')
  world.clock = clock
  world.breakdown = breakdown(10_000)
  const older = step($)
  await clock.settle()
  world.clock = undefined
  world.breakdown = breakdown(20_000)
  await step($)
  await clock.advance(1)
  await older
  expect((await label($)).text).toBe('133k left')
})

test('the gauge follows requests, agents finishing, commands, and measurements', async ($, on) => {
  const world = host(on)
  await start($)
  const after = async (messages: number, act: () => Promise<unknown>) => {
    world.during = () => {
      world.breakdown = breakdown(messages)
    }
    await act()
    return (await label($)).text
  }
  expect((await label($)).text).toBe('153k left')
  expect(await after(30_000, () => $.session.measure({ context: { window: 200_000 }, rateLimits: [], changed: ['context'] }))).toBe('123k left')
  expect(await after(1_000, () => $.command.run({ command: 'compact', args: '', origin: { kind: 'composer' }, presentation: { isFullscreen: false, columns: 80 } }))).toBe('152k left')
  world.agents = [agent('a', 50_000)]
  await step($, 'a')
  expect((await band($)).props?.width).toBe(106)
  world.during = () => {
    world.agents = [agent('a', 50_000, { status: 'completed' })]
  }
  await $.agent.report({ agentId: 'a', subagentType: 'Explore', provider: { plugin: 'engine', tier: 'core' }, status: 'completed', text: '' })
  expect((await band($)).props?.width).toBe(96)
  // A request is read as it is about to be sent.
  world.breakdown = breakdown(10_000)
  await step($)
  expect((await label($)).text).toBe('143k left')
})

test('the tooltip lists the details', async ($, on) => {
  host(on, {
    window: 1_000_000,
    breakdown: breakdown(26_000, {
      autocompactSource: 'settings',
      apiUsage: { input_tokens: 20, output_tokens: 1_200, cache_read_input_tokens: 36_000, cache_creation_input_tokens: 3_000 },
      agents: [{ agentType: 'reviewer', source: 'userSettings', tokens: 300 }],
      skills: { totalSkills: 3, includedSkills: 2, tokens: 700, skillFrontmatter: [{ name: 'pdf', source: 'built-in', tokens: 400 }, { name: 'docs', source: 'built-in', tokens: 200 }, { name: 'tiny', source: 'built-in', tokens: 100 }] },
      slashCommands: { totalCommands: 9, includedCommands: 8, tokens: 100 },
    }),
  })
  await start($)

  expect(await tooltip($)).toBe(`claude-opus-5-5: 40k of 200k tokens used (20%)
127k left until compaction at 167k
Limited to 200k of the model's 1M (settings)
Last response: 36k from cache, 3k newly cached, 20 uncached, 1k output

System prompt: 4k (2%)
Memory files: 10k (5%)
Messages: 26k (13%)
Free space: 127k (64%)
Autocompact buffer: 33k (17%)

Not loaded: Tools on demand: 19k (10%)

Largest: /home/hixie/CLAUDE.md: 10k (5%)
Largest: ci tools: 1k (1%)
Largest: pdf skill: 400 (0%)
Largest: reviewer agent: 300 (0%)
Largest: docs skill: 200 (0%)

Loaded: memory files: 1, MCP tools: 2 of 3, custom agents: 1, skills: 2 of 3, commands: 8 of 9`)
})

test('the tooltip says how much the turn has added, or taken away', async ($, on) => {
  const world = host(on)
  await start($)
  const grown = async (messages: number, act: () => Promise<unknown> = () => step($)) => {
    world.breakdown = breakdown(messages)
    await act()
    return (await tooltip($)).split('\n').find(line => line.startsWith('This turn'))
  }
  expect(await tooltip($)).not.toContain('This turn')
  await $.turn.start({ turnId: 't', text: '' })
  // Counted from the turn's first request.
  expect(await grown(1_000)).toBeUndefined()
  expect(await grown(13_000)).toBe('This turn: +12k')
  // An agent's turn is part of the main conversation's.
  await $.turn.start({ turnId: 'u', text: '', agentId: 'a' })
  expect(await grown(16_000)).toBe('This turn: +15k')
  // Compaction during the turn starts the count again.
  expect(await grown(0)).toBeUndefined()
  expect(await grown(2_000)).toBe('This turn: +2k')

  await $.turn.start({ turnId: 'v', text: '' })
  expect(await grown(20_000)).toBeUndefined()
  expect(await grown(50_000)).toBe('This turn: +30k')
  // A command that changes nothing leaves the count as it is.
  const command = (name: string) => $.command.run({ command: name, args: '', origin: { kind: 'composer' }, presentation: { isFullscreen: false, columns: 80 } })
  expect(await grown(50_000, () => command('cost'))).toBe('This turn: +30k')
  expect(await grown(5_000, () => command('compact'))).toBeUndefined()
})

test('without automatic compaction, the tooltip says so', async ($, on) => {
  host(on, { breakdown: breakdown(26_000, { isAutoCompactEnabled: false, autoCompactThreshold: undefined }) })
  await start($)

  expect((await tooltip($)).split('\n')[1]).toBe('160k left; automatic compaction is off')
})

test('without a breakdown, the band is left to the engine', async ($, on) => {
  host(on, { breakdown: null })
  await start($)

  expect(await band($)).toEqual({ texts: [{ text: 'engine', color: undefined }], source: '', props: undefined })
})

test('a context window that cannot be read is reported', async ($, on) => {
  const world = host(on, { fails: 'no session' })
  await start($)

  for (const surface of ['terminal', ...DRAWN] as const) {
    expect((await band($, surface)).texts).toEqual([{ text: expect.stringMatching(/^context: ERROR: .*no session/u), color: undefined }])
  }
  world.fails = undefined
  await step($)
  expect((await label($)).text).toBe('153k left')
})

test('the gauge keeps its width beside the buttons, unless it shows an error', async ($, on) => {
  const world = host(on)
  const shrinks = async () => {
    const ui = await $.ui.mount({ ...BAND, surface: 'desktop' })
    const columns = (await ui.findAll({ type: 'Box' })).filter(({ props }) => props.flexDirection === 'column')
    await ui.unmount()
    return columns.map(({ props }) => props.flexShrink)
  }
  await start($)
  expect(await shrinks()).toEqual([0])
  world.fails = 'no session'
  await step($)
  expect(await shrinks()).toEqual([1])
})

test('the gauge yields to a survey', async ($, on) => {
  host(on)
  await start($)

  const ui = await $.ui.mount({ ...BAND, props: { ...BAND.props, hasSurvey: true }, surface: 'desktop' })
  expect((await ui.findAll({})).map(({ text }) => text)).toEqual(['engine'])
  await ui.unmount()
})
