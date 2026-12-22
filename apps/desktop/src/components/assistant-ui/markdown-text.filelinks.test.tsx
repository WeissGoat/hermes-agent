import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import { MarkdownTextContent } from './markdown-text'

// Regression for #82140: a plain filesystem href in assistant markdown
// (`[report](/home/user/report.md)`) rendered as a bare dead anchor —
// file:// is blocked in the renderer, and on a remote gateway the path
// isn't on this disk at all. Such links must route through the preview
// pipeline (PreviewAttachment → normalizeOrLocalPreviewTarget), which
// resolves the path at VIEW time against the session's backend: local
// connections read the file directly, remote connections fetch it over the
// authenticated /api/fs bridge. Media-extension paths keep their inline
// player instead.
describe('MarkdownLink filesystem hrefs', () => {
  afterEach(cleanup)

  it('routes an absolute file path link through the preview attachment', async () => {
    render(<MarkdownTextContent isRunning={false} text="Wrote it: [report](/home/user/report.md)" />)

    // PreviewAttachment paints the filename + an Open preview button —
    // that's the view-time door, not a dead <a>.
    await screen.findByText('report.md')
    expect(screen.getByRole('button', { name: 'Open preview' })).toBeTruthy()
    expect(document.querySelector('a[href="/home/user/report.md"]')).toBeNull()
  })

  it('routes file:// and ~/ links the same way', async () => {
    render(
      <MarkdownTextContent isRunning={false} text={'See [notes](file:///srv/data/notes.txt) and [todo](~/todo.md)'} />
    )

    await screen.findByText('notes.txt')
    await screen.findByText('todo.md')
    expect(screen.getAllByRole('button', { name: 'Open preview' })).toHaveLength(2)
  })

  it('routes angle-bracket file links whose path contains spaces', async () => {
    // CommonMark requires `<...>` destinations for paths with spaces; the
    // old FILE_LINK_RE charset `[^\)\s]*` couldn't match them, so the link
    // fell through to harden and rendered as "label [blocked]".
    render(<MarkdownTextContent isRunning={false} text={'See [notes](<~/My Notes/todo with spaces.md>)'} />)

    await screen.findByText('todo with spaces.md')
    expect(screen.getByRole('button', { name: 'Open preview' })).toBeTruthy()
    expect(screen.queryByText(/blocked/)).toBeNull()
  })

  it('routes percent-encoded file links through the same preview pipeline', async () => {
    // Markdown renderers emit the href percent-encoded; the renderer keeps
    // the encoded form in the card label, and the electron side retries the
    // decoded on-disk path when the file is opened.
    render(<MarkdownTextContent isRunning={false} text={'See [notes](~/My%20Notes/todo%20with%20spaces.md)'} />)

    await screen.findByText('todo%20with%20spaces.md')
    expect(screen.getByRole('button', { name: 'Open preview' })).toBeTruthy()
  })

  it('renders a media player for a media-extension path link', async () => {
    const { container } = render(<MarkdownTextContent isRunning={false} text="[clip](/tmp/demo.mp4)" />)

    await waitFor(() => expect(container.querySelector('video')).not.toBeNull())
    expect(container.querySelector('a[href="/tmp/demo.mp4"]')).toBeNull()
  })

  it('leaves anchors and relative links out of the preview pipeline', () => {
    render(
      <MarkdownTextContent
        isRunning={false}
        text={'[frag](#section-2) and [rel](docs/guide.md) and [site](https://example.com)'}
      />
    )

    // Fragment anchors survive untouched; relative links are NOT rewritten
    // (they keep Streamdown's pre-existing handling) — neither gains a
    // preview affordance.
    expect(screen.queryByRole('button', { name: 'Open preview' })).toBeNull()
    expect(document.querySelector('a[href="#section-2"]')).not.toBeNull()
  })
})

describe('image paths in inline code', () => {
  afterEach(cleanup)

  it.each([
    'G:\\renders\\frame 01.png',
    '/tmp/renders/frame.webp',
    './output/frame.jpg',
    '~/Pictures/frame.png',
    'file:///C:/renders/frame.png',
    '../renders/frame.png'
  ])('keeps %s selectable and offers a preview', async path => {
    const marker = String.fromCharCode(96)
    const { container } = render(<MarkdownTextContent isRunning={false} text={'Result: ' + marker + path + marker} />)

    await screen.findByRole('button', { name: 'Open preview' })
    expect(container.querySelector('code')?.textContent).toBe(path)
    expect(container.querySelector('[data-selectable-text="true"]')).not.toBeNull()
  })

  it('leaves network shares and fenced code as text', () => {
    const text = '`\\\\server\\renders\\frame.png`\n\n```\n/tmp/example.png\n```'
    render(<MarkdownTextContent isRunning={false} text={text} />)
    expect(screen.queryByRole('button', { name: 'Open preview' })).toBeNull()
  })

  it('offers the preview inside a table cell', async () => {
    const path = 'G:\\renders\\frame.png'
    const marker = String.fromCharCode(96)

    const { container } = render(
      <MarkdownTextContent isRunning={false} text={'| Image |\n| --- |\n| ' + marker + path + marker + ' |'} />
    )

    const preview = await screen.findByRole('button', { name: 'Open preview' })
    expect(preview.closest('td')).not.toBeNull()
    expect(container.querySelector('td code')?.textContent).toBe(path)
  })

  it('keeps an existing link label and ordinary code intact', async () => {
    const marker = String.fromCharCode(96)
    render(
      <MarkdownTextContent
        isRunning={false}
        text={
          '[' + marker + '/tmp/frame.png' + marker + '](https://example.com/image) and ' + marker + '/help' + marker
        }
      />
    )

    const link = await screen.findByRole('link')
    expect(link.getAttribute('href')).toBe('https://example.com/image')
    expect(link.textContent).toContain('/tmp/frame.png')
    expect(screen.queryByRole('button', { name: 'Open preview' })).toBeNull()
    expect(screen.getByText('/help')).toBeTruthy()
  })
})
