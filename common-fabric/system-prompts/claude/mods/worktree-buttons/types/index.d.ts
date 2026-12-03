/** What pressing a button does. */
export type WorktreeAction =
  /** Runs a command. */
  | { kind: 'run'; argv: readonly string[] }
  /**
   * Runs a command whose argv is iterm-run and its argument, which runs that
   * argument in the shell of iTerm2's frontmost session, and brings iTerm2
   * forward when that shell is busy.
   */
  | { kind: 'terminal'; argv: readonly string[] }
  /** Sends the session a message, as if the person had typed it. */
  | { kind: 'say'; text: string }

export type WorktreeButton = {
  /**
   * The worktree identifier, as the session title gives it, or the topic,
   * such as top/1234.
   */
  id: string
  /** The text the band shows for the worktree or topic. */
  label: string
  /** What a press does, or null when the worktree offers nothing to do. */
  action: WorktreeAction | null
  /** Dim buttons drawn beside the first, in order. */
  alternates?: readonly WorktreeAlternate[]
}

export type WorktreeAlternate = { label: string; action: WorktreeAction }

/** The main conversation's compactions. */
export type Compactions =
  | {
    kind: 'counted'
    /** The ids of the compactions' summaries in the transcript, oldest first. */
    uuids: readonly string[]
    /** The text of the latest summary, or '' when there is none. */
    latest: string
  }
  /** Why the transcript could not be read. */
  | { kind: 'error'; text: string }

declare module 'claude-code' {
  /** The context window as it was last read. */
  export type ContextReading =
    | {
      kind: 'usage'
      /** The model's window, in tokens, which compaction may use only part of. */
      window: number
      breakdown: SessionContextBreakdown
      /** The tokens the main conversation's latest turn has added so far, since it was last compacted. */
      grown: number
      /** The agents that have not finished, the fullest first. */
      agents: readonly AgentInfo[]
    }
    /** Why the context window could not be read. */
    | { kind: 'error'; text: string }

  interface PluginState {
    'worktree-buttons': {
      /** The buttons, or null while they are being worked out. */
      entries: readonly WorktreeButton[] | null
      /** The keys of the buttons whose presses have not finished. */
      pending: readonly string[]
      /** The context window, or null while the engine has no figures for it. */
      context: ContextReading | null
      /** The compactions, or null until the transcript has been read. */
      compactions: Compactions | null
    }
  }
}
