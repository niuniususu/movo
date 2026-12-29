/**
 * Pure presentation helpers for the new-conversation capability launcher.
 *
 * The public catalog (`GET /api/business-agents`) carries two optional
 * presentation fields on top of the prepared capability entries:
 *   - `avatar`: emoji / short text / `http(s)://` image URL / `data:image/...`
 *   - `examplePrompts`: deduped non-empty strings (the server caps them at 6)
 * Kept free of Vue/DOM/api-client imports so the mapping rules stay unit-testable.
 */
import type { BusinessCapabilityAgent } from '../../api/businessCapabilities'

/** How many example prompt chips one agent may show in the launcher. */
export const MAX_VISIBLE_EXAMPLE_PROMPTS = 3
/** Upper bound (in code points) for the short title carried by `use`. */
export const EXAMPLE_PROMPT_TITLE_MAX_CHARS = 24
/** Max code points kept for a text/emoji avatar rendered inside an icon tile. */
export const MAX_TEXT_AVATAR_CHARS = 4

export interface ResolvedAgentAvatar {
  kind: 'image' | 'text'
  /** Only set for `kind === 'image'` (http(s):// or data:image/...). */
  src: string
  /** Only set for `kind === 'text'` (emoji / short text). */
  text: string
}

export interface CapabilityExample {
  /** Trimmed prompt exactly as the catalog sent it — this is what `use` sends. */
  prompt: string
  /** Derived short title for the emitted `title` field. */
  title: string
}

export interface CapabilityAgentExamples {
  key: string
  agentName: string
  displayName: string
  profession: string
  avatar: ResolvedAgentAvatar
  examples: CapabilityExample[]
}

type AvatarSource = Pick<BusinessCapabilityAgent, 'avatar' | 'icon' | 'name'>
type ExampleSource = Pick<BusinessCapabilityAgent, 'key' | 'name' | 'displayName' | 'profession' | 'avatar' | 'icon' | 'examplePrompts'>

const IMAGE_AVATAR_PATTERN = /^(?:https?:\/\/|data:image\/)/i

/** Only http(s) and data:image values become an <img>; anything else is plain text. */
export function isImageAvatar(value: unknown): boolean {
  return typeof value === 'string' && IMAGE_AVATAR_PATTERN.test(value.trim())
}

/** Split by code point so emoji / CJK characters are never cut in half. */
function codePoints(value: string): string[] {
  return Array.from(value)
}

function clampTextAvatar(value: string): string {
  return codePoints(value).slice(0, MAX_TEXT_AVATAR_CHARS).join('')
}

/**
 * Avatar precedence: `avatar` image URL → `avatar` text/emoji → legacy `icon`
 * → first character of the agent name → a neutral dot.
 */
export function resolveAgentAvatar(agent: AvatarSource | null | undefined): ResolvedAgentAvatar {
  const avatar = typeof agent?.avatar === 'string' ? agent.avatar.trim() : ''
  if (isImageAvatar(avatar)) return { kind: 'image', src: avatar, text: '' }
  if (avatar) return { kind: 'text', src: '', text: clampTextAvatar(avatar) }
  const icon = typeof agent?.icon === 'string' ? agent.icon.trim() : ''
  if (icon) return { kind: 'text', src: '', text: clampTextAvatar(icon) }
  const name = typeof agent?.name === 'string' ? agent.name.trim() : ''
  return { kind: 'text', src: '', text: codePoints(name)[0] || '·' }
}

/** Single-line short title derived from a free-form example prompt (~24 chars). */
export function shortPromptTitle(prompt: unknown, maxChars = EXAMPLE_PROMPT_TITLE_MAX_CHARS): string {
  const text = typeof prompt === 'string' ? prompt.replace(/\s+/g, ' ').trim() : ''
  if (!text) return ''
  const limit = Number.isFinite(maxChars) && maxChars > 0 ? Math.floor(maxChars) : EXAMPLE_PROMPT_TITLE_MAX_CHARS
  const chars = codePoints(text)
  if (chars.length <= limit) return text
  return chars.slice(0, limit).join('').trimEnd() + '…'
}

/**
 * Filter / trim / dedupe the public `examplePrompts` array and cap how many are
 * shown per agent. Internal whitespace of a prompt is preserved (it is sent
 * verbatim); only the derived title is collapsed to one line.
 */
export function normalizeExamplePrompts(values: unknown, max = MAX_VISIBLE_EXAMPLE_PROMPTS): CapabilityExample[] {
  if (!Array.isArray(values)) return []
  const limit = Number.isFinite(max) ? Math.max(0, Math.floor(max)) : MAX_VISIBLE_EXAMPLE_PROMPTS
  if (limit === 0) return []
  const seen = new Set<string>()
  const out: CapabilityExample[] = []
  for (const value of values) {
    if (typeof value !== 'string') continue
    const prompt = value.trim()
    if (!prompt || seen.has(prompt)) continue
    seen.add(prompt)
    out.push({ prompt, title: shortPromptTitle(prompt) })
    if (out.length >= limit) break
  }
  return out
}

/** Per-agent example prompt groups for the launcher (agents without examples are omitted). */
export function collectAgentExamples(agents: unknown, maxPerAgent = MAX_VISIBLE_EXAMPLE_PROMPTS): CapabilityAgentExamples[] {
  if (!Array.isArray(agents)) return []
  const groups: CapabilityAgentExamples[] = []
  for (const raw of agents as ExampleSource[]) {
    if (!raw || typeof raw !== 'object') continue
    const examples = normalizeExamplePrompts(raw.examplePrompts, maxPerAgent)
    if (!examples.length) continue
    const key = typeof raw.key === 'string' ? raw.key : ''
    const agentName = typeof raw.name === 'string' ? raw.name : ''
    const displayName = (typeof raw.displayName === 'string' && raw.displayName.trim()) || agentName || key
    const profession = typeof raw.profession === 'string' ? raw.profession.trim() : ''
    groups.push({ key, agentName, displayName, profession, avatar: resolveAgentAvatar(raw), examples })
  }
  return groups
}
