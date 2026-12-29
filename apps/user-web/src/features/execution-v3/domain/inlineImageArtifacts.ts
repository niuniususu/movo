import MarkdownIt from 'markdown-it'
import type { ArtifactItem } from './delivery'

const parser = new MarkdownIt({ html: false })

function identity(url: string): string {
  try {
    const value = new URL(url)
    return `${value.origin}${decodeURIComponent(value.pathname)}`
  } catch { return url }
}

export function inlineImageUrls(content: string, artifactImages: Record<string, string> = {}): Set<string> {
  const urls = new Set<string>()
  for (const block of parser.parse(content, {})) {
    for (const token of block.children || []) {
      if (token.type !== 'image') continue
      const raw = token.attrGet('src') || ''
      urls.add(identity(resolveArtifactImageSrc(raw, artifactImages) || raw))
    }
  }
  return urls
}

/** Resolve artifact://<id> (or a unique filename) to a concrete artifact URL. */
export function resolveArtifactImageSrc(raw: string, artifactImages: Record<string, string> = {}): string | null {
  const value = String(raw || '').trim()
  if (!value) return null
  if (value.toLowerCase().startsWith('artifact://')) {
    let key = value.slice('artifact://'.length)
    try { key = decodeURIComponent(key) } catch { /* keep raw key */ }
    return artifactImages[key] || null
  }
  return Object.prototype.hasOwnProperty.call(artifactImages, value) ? artifactImages[value] : null
}

/**
 * Lookup for `artifact://<id>` images and for the output list, so an inline
 * image is listed as a compact row instead of a second full card.
 * Keys: artifact id, MOVO artifactId, and unique filenames.
 */
export function artifactImageSources(artifacts: ArtifactItem[]): Record<string, string> {
  const sources: Record<string, string> = {}
  const names = new Map<string, string | null>()
  for (const item of artifacts) {
    const src = item.signed_url || item.url
    if (!src) continue
    if (item.id) sources[item.id] = src
    if (item.artifactId) sources[item.artifactId] = src
    const filename = item.filename || item.relative_path?.split('/').at(-1)
    if (filename) names.set(filename, names.has(filename) ? null : src)
  }
  for (const [name, src] of names) if (src && !sources[name]) sources[name] = src
  return sources
}
export function imageIsInline(artifact: ArtifactItem, urls: Set<string>): boolean {
  return [artifact.url, artifact.signed_url].some(url => Boolean(url && urls.has(identity(url))))
}
