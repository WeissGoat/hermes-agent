import { type ChatMessage, parseStoredToolResult } from '@/lib/chat-messages'
import { $backgroundStatusBySession, refreshBackgroundProcesses, stopBackgroundProcess } from '@/store/composer-status'

// A legacy sidecar can't associate registry entries with the input that
// launched them. Only a paired terminal spawn result proves that association.
function legacySpawns(history: readonly ChatMessage[], cut: number) {
  const kept = new Set<string>()
  const discarded = new Set<string>()
  for (const [index, message] of history.entries()) {
    if (message.role !== 'assistant') {
      continue
    }
    for (const part of message.parts) {
      if (
        part.type !== 'tool-call' ||
        part.toolName !== 'terminal' ||
        part.args?.background !== true ||
        part.unpairedStoredToolResult ||
        part.sourceRowArchived
      ) {
        continue
      }

      const result = parseStoredToolResult(part.result)
      if (!result || typeof result !== 'object' || !('session_id' in result) || typeof result.session_id !== 'string') {
        continue
      }

      const ids = index < cut ? kept : discarded
      ids.add(result.session_id)
    }
  }
  for (const id of kept) {
    discarded.delete(id)
  }
  return discarded
}

export async function reconcileRewindProcesses(
  sessionId: string,
  canonical: boolean,
  history: readonly ChatMessage[],
  rowId?: number,
  messageId?: string
) {
  const rows = $backgroundStatusBySession.get()[sessionId]
  if (!rows?.length) {
    return
  }

  if (canonical) {
    // The owner committed the rewind, including its process cleanup. A
    // process that arrived during the request may belong to the new turn.
    void refreshBackgroundProcesses(sessionId)
    return
  }

  const cut = history.findIndex(
    m => m.role === 'user' && (rowId !== undefined ? m.rowId === rowId : m.id === messageId)
  )
  if (cut < 0) {
    return
  }

  const discarded = legacySpawns(history, cut)
  await Promise.all(
    rows
      .filter(item => item.state === 'running' && discarded.has(item.id))
      .map(item => stopBackgroundProcess(sessionId, item.id))
  )
}
