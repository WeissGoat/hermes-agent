import type { ChatMessage } from './types'

export interface CronRun {
  id: string
  timestamp?: number
  report: string
}

export type DisplayMessage = ChatMessage & { cronRuns?: CronRun[] }

// Only the runtime view folds adjacent reports. The turn planner, paging and
// row-id reconciliation still see every delivery. Keep the latest row as head.
export function createCronHistoryView() {
  const cache = new WeakMap<ChatMessage, { sources: ChatMessage[]; row: DisplayMessage }>()

  return function* cronHistoryView(messages: ChatMessage[]): Generator<DisplayMessage> {
    for (let i = 0; i < messages.length; i++) {
      const first = messages[i]

      if (!first.cronJobId || first.hidden || first.role !== 'system') {
        yield first
        continue
      }

      const start = i
      let next = messages[i + 1]

      while (next?.cronJobId === first.cronJobId && next.role === 'system' && !next.hidden) {
        i++
        next = messages[i + 1]
      }

      if (i === start) {
        yield first
        continue
      }

      const previous = cache.get(first)
      if (previous?.sources.length === i - start + 1 && previous.sources.every((m, n) => m === messages[start + n])) {
        yield previous.row
        continue
      }

      const sources = messages.slice(start, i + 1)
      const runs = new Map<string, CronRun>()
      for (const { id, timestamp, asyncResult } of sources) {
        runs.set(id, { id, timestamp, report: asyncResult ?? '' })
      }

      const row = { ...messages[i], cronRuns: [...runs.values()].reverse() }
      cache.set(first, { sources, row })
      yield row
    }
  }
}
