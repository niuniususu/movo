/**
 * Shared UI types for editable HTML artifacts (T-0096).
 */
import type { ArtifactCommentAnchor } from '../../api/artifactDocs'

/** Public `payload.ui` directive of an artifact version (never carries html). */
export interface ArtifactDirective {
  v?: number
  type: string
  artifactId?: string
  title?: string
  version?: number
  kind?: string
  author?: string
  status?: string
  /** Not part of the public wire shape today; tolerated when present (e.g. v1/legacy payloads). */
  summary?: string
  latestSummary?: string
  data?: Record<string, any>
  [key: string]: any
}

/** Normalized directive used by the card / registry. */
export interface ArtifactDirectiveView {
  artifactId: string
  title: string
  version: number
  kind: string
  author: string
  summary: string
}

/** Latest known state of one artifact across directives, API reads and saves. */
export interface ArtifactMeta {
  artifactId: string
  title?: string
  version: number
  author?: string
  kind?: string
  summary?: string
  updatedAt?: string | null
}

export type ArtifactMode = 'view' | 'edit' | 'comment'

export type ArtifactNoticeKind = 'info' | 'success' | 'warning' | 'error'

export interface ArtifactNotice {
  text: string
  kind: ArtifactNoticeKind
}

/** Anchor posted from the iframe bridge (`movo:artifact-comment`). */
export type ArtifactBridgeAnchor = ArtifactCommentAnchor
