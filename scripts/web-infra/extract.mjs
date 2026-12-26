#!/usr/bin/env node
// T-0104a — stdin JSON {html, url} -> webxtract 0.0.7 -> stdout JSON.
// Called by bridge.py as a subprocess so large HTML never goes through argv.
// webxtract is vendored (MIT) at ./vendor/webxtract (npm webxtract@0.0.7,
// zero runtime dependencies, local model, no network, no browser).
import { extract } from './vendor/webxtract/dist/index.js'

async function readStdin() {
  const chunks = []
  for await (const chunk of process.stdin) chunks.push(chunk)
  return Buffer.concat(chunks).toString('utf8')
}

async function main() {
  const t0 = performance.now()
  try {
    const raw = await readStdin()
    let input
    try {
      input = JSON.parse(raw)
    } catch {
      throw new Error('invalid stdin JSON')
    }
    const html = typeof input?.html === 'string' ? input.html : ''
    const url = typeof input?.url === 'string' ? input.url : ''
    if (!html.trim()) throw new Error('html is required')
    const result = await extract(html, { url, formats: ['markdown'] })

    let markdown = typeof result.markdown === 'string' ? result.markdown : ''
    const bodyText = typeof result.bodyText === 'string' ? result.bodyText : ''
    let fallback
    const mdLen = markdown.trim().length
    const bodyLen = bodyText.trim().length
    if (bodyText.trim() && (mdLen === 0 || (mdLen < 200 && bodyLen > mdLen * 2))) {
      markdown = bodyText
      fallback = 'bodyText'
    }
    const out = {
      ok: true,
      ...result,
      markdown,
      ...(fallback ? { fallback } : {}),
      ms: Math.round(performance.now() - t0),
    }
    process.stdout.write(JSON.stringify(out))
  } catch (err) {
    process.stdout.write(JSON.stringify({
      ok: false,
      error: String((err && err.message) || err).slice(0, 500),
      ms: Math.round(performance.now() - t0),
    }))
  }
}

main()
