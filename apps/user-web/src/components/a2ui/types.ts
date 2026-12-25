/**
 * A2UI surface model (renderer subset of the dsh-a2ui 0.7.1 protocol).
 *
 * A tool call to `a2ui` carries `args.messages` — A2UI 1.0 messages
 * (`createSurface` / `updateComponents` / `updateDataModel` / `deleteSurface`).
 * The plugin's structured result (`result.data.meta.presentationMeta`) carries
 * the same messages under `messages` plus a summary `surfaces` list. This
 * module folds those messages into renderable surfaces.
 */
export interface A2uiComponentDef {
  id: string
  component: string
  [key: string]: unknown
}

export interface A2uiSurfaceState {
  surfaceId: string
  catalogId: string
  components: Record<string, A2uiComponentDef>
  /** Insertion order of component ids (used for stable fallbacks). */
  order: string[]
  dataModel: unknown
  sendDataModel: boolean
}

export interface A2uiPayload {
  /** Stable key for v-for (tool call id when available). */
  key: string
  title: string
  presentation: 'card' | 'compact'
  surfaces: A2uiSurfaceState[]
  warnings: string[]
  source: 'args' | 'meta'
  toolName: string
}

export const A2UI_DEFAULT_CATALOG = 'dsh-a2ui/catalog/v1'

/** Resolved chart series shared by the Bar/Line chart components. */
export interface A2uiChartSeries {
  label: string
  values: (number | null)[]
  color: string
}

/** Resolved pie slice shared by the PieChart component. */
export interface A2uiPieSlice {
  label: string
  value: number
  color: string
}
