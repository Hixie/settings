import type { AgentInfo, ContextReading, ElementTable, EngineInterface, ModelUsage, Register, SessionContextBreakdown } from 'claude-code'

import { message } from './message.js'

// The gauge at the right of the band shows what fills the context window and
// how much room is left. The README describes what it shows.

const CONTEXT = { plugin: 'worktree-buttons', key: 'context' } as const

type Usage = Extract<ContextReading, { kind: 'usage' }>

// The agents that have not finished, the fullest first, of which the gauge shows
// the first SHOWN_AGENTS.
const SHOWN_AGENTS = 10

// The main conversation's latest turn, with the fewest tokens that have been in
// use during it: at its start or, when it compacted the conversation, after that.
let turn = { fewest: Infinity }

let generation = 0

export async function refreshContext($: EngineInterface) {
  generation += 1
  const mine = generation
  const during = turn
  let next: ContextReading | null
  try {
    const [{ context }, agents] = await Promise.all([$.session.usage({ breakdown: 'summary' }), $.agent.list()])
    const { window, breakdown } = context
    if (breakdown === undefined) {
      next = null
    } else {
      during.fewest = Math.min(during.fewest, breakdown.totalTokens)
      next = {
        kind: 'usage',
        window,
        breakdown,
        grown: breakdown.totalTokens - during.fewest,
        agents: agents
          .filter(({ status }) => !['completed', 'failed', 'killed'].includes(status))
          .sort((a, b) => agentFullness(b) - agentFullness(a)),
      }
    }
  } catch (error) {
    next = { kind: 'error', text: message(error) }
  }
  // Only the latest refresh changes what the gauge shows.
  if (mine === generation) {
    await $.state.set(CONTEXT, next)
  }
}

export async function contextReading($: EngineInterface) {
  const { value = null } = await $.state.get(CONTEXT)
  return value
}

function short(tokens: number) {
  if (tokens < 1000) {
    return `${tokens}`
  }
  const thousands = Math.round(tokens / 1000)
  return thousands < 1000 ? `${thousands}k` : `${Number((tokens / 1e6).toFixed(2))}M`
}

function percent(part: number, whole: number) {
  return `${Math.round((100 * part) / whole)}%`
}

// A name, cut so that the drawing, which repeats the tooltip for each part of the
// bar, stays within the size the engine allows.
function cut(name: string) {
  return name.length > 60 ? `${name.slice(0, 59)}…` : name
}

function amount(name: string, tokens: number, whole: number) {
  return `${cut(name)}: ${short(tokens)} (${percent(tokens, whole)})`
}

function agentFullness({ tokenCount, contextWindowSize }: AgentInfo) {
  return contextWindowSize === undefined ? 0 : tokenCount / contextWindowSize
}

// What the fullness of a window means, by the colors the theme has for it.
function urgency(fraction: number) {
  return fraction < 0.6 ? 'success' : fraction < 0.85 ? 'warning' : 'error'
}

// A drawing cannot name the theme's colors. These can be told from a light
// background and from a dark one.
const URGENCY_FILL = { success: '#2e9e5b', warning: '#c98500', error: '#e5484d' } as const

// What the gauge draws for each color the engine gives a row of the breakdown.
const ROW_FILL: ReadonlyMap<string, string> = new Map([
  ['promptBorder', '#9aa0aa'],
  ['inactive', '#6f7580'],
  ['claude', '#d97757'],
  ['warning', '#ca8a04'],
  ['permission', '#5769f7'],
  ['purple_FOR_SUBAGENTS_ONLY', '#827dbd'],
  ['cyan_FOR_SUBAGENTS_ONLY', '#0891b2'],
  ['green_FOR_SUBAGENTS_ONLY', '#16a34a'],
])
const OTHER_FILL = '#c46686'
const TRACK = 'fill="#808080" fill-opacity="0.25"'

// The tokens at which the conversation is compacted or, when it is not
// compacted automatically, at which the window is full.
function limit({ autoCompactThreshold, rawMaxTokens }: SessionContextBreakdown) {
  return autoCompactThreshold ?? rawMaxTokens
}

function fullness(breakdown: SessionContextBreakdown) {
  return breakdown.totalTokens / limit(breakdown)
}

function left(breakdown: SessionContextBreakdown) {
  return `${short(Math.max(0, limit(breakdown) - breakdown.totalTokens))} left`
}

// The breakdown's rows in the order the bar shows them: what is used, then
// what is free, then what is kept for compaction.
function barRows({ categories }: SessionContextBreakdown) {
  return (['used', 'free', 'buffer'] as const).flatMap(kind => categories.filter(row => row.kind === kind && row.tokens > 0))
}

function lastResponse(usage: ModelUsage) {
  return `Last response: ${short(usage.cache_read_input_tokens)} from cache, ${short(usage.cache_creation_input_tokens)} newly cached, ${short(usage.input_tokens)} uncached, ${short(usage.output_tokens)} output`
}

function agentLine({ description, tokenCount, contextWindowSize }: AgentInfo) {
  return contextWindowSize === undefined ? `${cut(description)}: ${short(tokenCount)}` : amount(description, tokenCount, contextWindowSize)
}

// The largest single things in the window that the breakdown names, with each
// MCP server's loaded tools as one.
function largest({ memoryFiles, mcpTools, agents, skills, rawMaxTokens }: SessionContextBreakdown) {
  const servers = new Map<string, number>()
  for (const { serverName, tokens } of mcpTools.filter(({ isLoaded }) => isLoaded)) {
    servers.set(serverName, (servers.get(serverName) ?? 0) + tokens)
  }
  return [
    ...memoryFiles.map(({ path, tokens }) => ({ name: path, tokens })),
    ...[...servers].map(([name, tokens]) => ({ name: `${name} tools`, tokens })),
    ...agents.map(({ agentType, tokens }) => ({ name: `${agentType} agent`, tokens })),
    ...(skills?.skillFrontmatter ?? []).map(({ name, tokens }) => ({ name: `${name} skill`, tokens })),
  ].sort((a, b) => b.tokens - a.tokens).slice(0, 5).map(({ name, tokens }) => `Largest: ${amount(name, tokens, rawMaxTokens)}`)
}

function counts({ mcpTools, memoryFiles, agents, skills, slashCommands }: SessionContextBreakdown) {
  return [
    `memory files: ${memoryFiles.length}`,
    `MCP tools: ${mcpTools.filter(({ isLoaded }) => isLoaded).length} of ${mcpTools.length}`,
    `custom agents: ${agents.length}`,
    ...(skills === undefined ? [] : [`skills: ${skills.includedSkills} of ${skills.totalSkills}`]),
    ...(slashCommands === undefined ? [] : [`commands: ${slashCommands.includedCommands} of ${slashCommands.totalCommands}`]),
  ].join(', ')
}

// The tooltip's paragraphs, each a list of lines, the most useful first.
function details({ breakdown, window, grown, agents }: Usage) {
  const { model, totalTokens, rawMaxTokens, categories, apiUsage } = breakdown
  return [
    [
      `${model}: ${short(totalTokens)} of ${short(rawMaxTokens)} tokens used (${percent(totalTokens, rawMaxTokens)})`,
      breakdown.autoCompactThreshold === undefined
        ? `${left(breakdown)}; automatic compaction is off`
        : `${left(breakdown)} until compaction at ${short(breakdown.autoCompactThreshold)}`,
      ...(rawMaxTokens < window ? [`Limited to ${short(rawMaxTokens)} of the model's ${short(window)} (${breakdown.autocompactSource})`] : []),
      ...(grown === 0 ? [] : [`This turn: +${short(grown)}`]),
      ...(apiUsage === null ? [] : [lastResponse(apiUsage)]),
    ],
    barRows(breakdown).map(({ name, tokens }) => amount(name, tokens, rawMaxTokens)),
    categories.filter(({ kind }) => kind === 'deferred').map(({ name, tokens }) => `Not loaded: ${amount(name, tokens, rawMaxTokens)}`),
    [...agents.slice(0, SHOWN_AGENTS).map(agentLine), ...(agents.length > SHOWN_AGENTS ? [`and ${agents.length - SHOWN_AGENTS} more agents`] : [])],
    largest(breakdown),
    [`Loaded: ${counts(breakdown)}`],
  ].filter(lines => lines.length > 0).map(lines => lines.join('\n')).join('\n\n')
}

const ESCAPES: Readonly<Record<string, string>> = { '&': '&amp;', '<': '&lt;', '>': '&gt;' }

function title(...paragraphs: readonly string[]) {
  // XML does not allow control characters, unpaired surrogates, or U+FFFE and
  // U+FFFF.
  return `<title>${paragraphs.join('\n\n').replace(/[&<>]|[^\P{Cc}\n]|[\p{Cs}\uFFFE\uFFFF]/gu, character => ESCAPES[character] ?? ' ')}</title>`
}

const HEIGHT = 18
const BAR = { x: 0, y: 5, width: 96, height: 8 } as const
const AGENT = { width: 4, pitch: 6, y: 3, height: 12 } as const

function bar(breakdown: SessionContextBreakdown, rest: string) {
  const rows = barRows(breakdown)
  const total = rows.reduce((sum, { tokens }) => sum + tokens, 0)
  let start = 0
  return rows.map(({ name, tokens, color, kind }) => {
    const x = BAR.x + (BAR.width * start) / total
    start += tokens
    const width = BAR.x + (BAR.width * start) / total - x
    // Only what is used is solid.
    const fill = kind === 'used' ? `fill="${ROW_FILL.get(color) ?? OTHER_FILL}"` : kind === 'free' ? TRACK : 'fill="#808080" fill-opacity="0.6"'
    return `<rect x="${x.toFixed(2)}" y="${BAR.y}" width="${width.toFixed(2)}" height="${BAR.height}" ${fill}>${title(amount(name, tokens, breakdown.rawMaxTokens), rest)}</rect>`
  }).join('')
}

// A column for each agent, filled as far as its window is.
function agentColumns(agents: readonly AgentInfo[]) {
  return agents.map((agent, index) => {
    const x = BAR.x + BAR.width + 4 + index * AGENT.pitch
    const fraction = Math.min(1, agentFullness(agent))
    const height = AGENT.height * fraction
    const column = (y: number, tall: number, fill: string) => `<rect x="${x}" y="${y.toFixed(2)}" width="${AGENT.width}" height="${tall.toFixed(2)}" ${fill}/>`
    return `<g>${title(agentLine(agent))}${column(AGENT.y, AGENT.height, TRACK)}${column(AGENT.y + AGENT.height - height, height, `fill="${URGENCY_FILL[urgency(fraction)]}"`)}</g>`
  }).join('')
}

export function contextSvg({ Box, Svg, Text }: Pick<ElementTable<'desktop' | 'mobile' | 'vscode'>, 'Box' | 'Svg' | 'Text'>, reading: ContextReading) {
  if (reading.kind === 'error') {
    return contextText({ Text }, reading)
  }
  const { breakdown } = reading
  const agents = reading.agents.slice(0, SHOWN_AGENTS)
  const rest = details(reading)
  const width = BAR.x + BAR.width + (agents.length === 0 ? 0 : 4 + agents.length * AGENT.pitch)
  // The rectangle that covers the drawing makes all of it show the tooltip.
  const source = `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${HEIGHT}" viewBox="0 0 ${width} ${HEIGHT}">`
    + title(rest)
    + `<clipPath id="bar"><rect x="${BAR.x}" y="${BAR.y}" width="${BAR.width}" height="${BAR.height}" rx="${BAR.height / 2}"/></clipPath>`
    + `<rect width="${width}" height="${HEIGHT}" fill-opacity="0"/>`
    + `<g clip-path="url(#bar)">${bar(breakdown, rest)}</g>`
    + agentColumns(agents)
    + '</svg>'
  // The room left is text rather than part of the drawing, so that its box is
  // as wide as the text and the gauge can be centered on what is below it.
  return (
    <Box flexDirection="row" alignItems="center" gap={1} flexShrink={0}>
      <Text tabular size="caption" weight="medium" color={urgency(fullness(breakdown))}>{left(breakdown)}</Text>
      <Svg source={source} alt={summary(breakdown)} width={width} height={HEIGHT} isInteractive />
    </Box>
  )
}

function summary(breakdown: SessionContextBreakdown) {
  return `context ${percent(breakdown.totalTokens, limit(breakdown))} full, ${left(breakdown)}`
}

export function contextText({ Text }: Pick<ElementTable, 'Text'>, reading: ContextReading) {
  return reading.kind === 'error'
    ? <Text dimColor wrap="truncate-end">{`context: ERROR: ${reading.text}`}</Text>
    : <Text tabular color={urgency(fullness(reading.breakdown))}>{summary(reading.breakdown)}</Text>
}

// Starts the count of what a turn of the main conversation adds.
export function startTurn() {
  turn = { fewest: Infinity }
}

export const registerContext: Register = on => {
  // After each of the main conversation's turns, once the figures have moved.
  on('session.measure', ($, e, next) => next(e).finally(() => void refreshContext($)))
  // An agent has finished.
  on('agent.report', ($, e, next) => next(e).finally(() => void refreshContext($)))
  // A command may compact or clear the conversation, or change the model.
  on('command.run', ($, e, next) => next(e).finally(() => void refreshContext($)))
  // Each request to the model, the main conversation's and the agents', as it
  // is about to be sent.
  on('turn.step', async function* ($, e, next) {
    void refreshContext($)
    return yield* next(e)
  })
}
