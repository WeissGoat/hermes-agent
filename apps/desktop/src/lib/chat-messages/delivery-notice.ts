import type { SessionMessage } from '@/types/hermes'

export interface DeliveryNotice {
  title: string
  body: string
  jobId?: string
}

// cron/scheduler_delivery.py wraps the same job's reports with a stable id.
// A title alone is not unique, and a human can paste the entire envelope.
const CRON_HEADER = /^Cronjob Response: ([^\r\n]+)\r?\n\(job_id: ([^\s)]+)\)\r?\n-{13}\r?\n\r?\n/

export function deliveryNotice(
  message: SessionMessage,
  metadata: Record<string, unknown> | null,
  text: string
): DeliveryNotice | undefined {
  const header = CRON_HEADER.exec(text)
  // New gateways declare presentation. Old local deliveries carry a completion
  // receipt instead. Never infer the author of an ordinary row from prose.
  const receipt = metadata?.completion_note
  if (
    metadata?.presentation !== 'notice' &&
    !(Array.isArray(receipt) && receipt.length) &&
    !(header && message.display_kind === 'internal_notification')
  ) {
    return undefined
  }

  if (header) {
    const [prefix, title, jobId] = header
    const footer = '\n\nTo stop or manage this job, send me a new message (e.g. "stop reminder ' + title + '").'
    const body = text.slice(prefix.length).replaceAll('\r\n', '\n')

    return { title, jobId, body: body.endsWith(footer) ? body.slice(0, -footer.length) : body }
  }

  const label = typeof metadata?.display_text === 'string' ? metadata.display_text.trim() : ''
  return { title: label || text.split('\n', 1)[0].trim(), body: text }
}
