/** Link/image URL policy shared by the assistant Markdown renderer and its tests. */

export function safeMarkdownUrl(raw: string): string | null {
  try {
    const url = new URL(raw)
    return ['http:', 'https:'].includes(url.protocol) ? url.href : null
  } catch { return null }
}

/** Whether markdown-it may keep a destination; artifact:// images are resolved to http(s) in inline(). */
export function markdownLinkAllowed(value: string): boolean {
  return Boolean(safeMarkdownUrl(value))
    || value.startsWith('sandbox:/')
    || /^artifact:\/\//i.test(value)
    || !/^[a-z][a-z0-9+.-]*:/i.test(value)
}