import { describe, expect, it } from 'vitest'

import { planConfirmedReload, planEdit, planReload, planRestore } from '@/app/session/hooks/use-prompt-actions/rewind'
import { visibleUserMessageIndices } from '@/app/session/hooks/use-prompt-actions/utils'
import type { SessionMessage } from '@/types/hermes'

import { toChatMessages } from './hydration'

const content = 'Cronjob Response: Review\n(job_id: 123abc)\n-------------\n\n**All done**'
const metadata = { completion_note: [JSON.stringify(['cron', 'local', 'run-1'])] }
const note: SessionMessage = {
  role: 'user',
  id: 14,
  display_kind: 'internal_notification',
  display_metadata: JSON.stringify(metadata),
  content
}

describe('scheduled deliveries in the origin chat', () => {
  it('stops retry, edit ordinals and failed-turn recovery at a stored cron result', async () => {
    const rows = toChatMessages([
      { role: 'user', id: 11, content: 'check' },
      note,
      {
        role: 'assistant',
        id: 15,
        display_kind: 'failed_turn',
        content: 'Your request was not processed. Send it again if you still want me to carry it out.'
      }
    ])
    expect(visibleUserMessageIndices(rows)).toEqual([0])
    expect(rows[1]).toMatchObject({ role: 'system', rowId: 14, cronJobId: '123abc', asyncResult: '**All done**' })
    expect(rows.at(-1)?.failedTurnRetry).toBeUndefined()
    expect(() => planRestore(rows, rows[1].id, { userOrdinal: 0 })).toThrow()
    expect(
      planEdit(rows, {
        role: 'user',
        sourceId: rows[1].id,
        parentId: null,
        content: [{ type: 'text', text: 'edit' }]
      } as never)
    ).toBeNull()
    expect(planReload(rows, null)).toBeNull()
    expect(await planConfirmedReload(rows, rows[0].id, async () => false)).toBeNull()
  })

  it('honors producer declarations and never reclassifies a pasted report as a notification', () => {
    const prompt = { role: 'user' as const, id: 1, content }
    for (const row of [
      prompt,
      { ...note, display_metadata: JSON.stringify({ ...metadata, presentation: 'user' }) },
      { ...note, display_metadata: JSON.stringify({ ...metadata, submission_id: 'sent' }) }
    ]) {
      expect(planReload(toChatMessages([row]), null)?.text).toBe(content)
    }
    const [declared, plain, next] = toChatMessages([
      { ...note, content: content.replaceAll('\n', '\r\n'), display_metadata: { presentation: 'notice' } },
      { ...note, id: 15, content: 'Status report\nNo changes' },
      prompt
    ])
    expect(declared).toMatchObject({ role: 'system', asyncResult: '**All done**' })
    expect(plain).toMatchObject({ role: 'system', asyncResult: 'Status report\nNo changes' })
    const [projected] = toChatMessages([{ ...note, display_content: 'Public result' }])
    expect(projected.asyncResult).toBe('Public result')
    expect(next.role).toBe('user')
    expect(planReload([declared, plain, next], null)?.truncateRowId).toBe(1)
  })
})
