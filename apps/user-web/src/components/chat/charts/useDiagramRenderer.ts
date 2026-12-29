import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch, type Ref } from 'vue'
import type { DiagramHandle, DiagramInput, DiagramKind } from './types'

type DiagramRenderer = (input: DiagramInput) => DiagramHandle | Promise<DiagramHandle>

/** Module cache only holds adapters whose dynamic import already succeeded, so
 * a transient chunk load failure can be retried by importing again. */
const renderers: Partial<Record<DiagramKind, DiagramRenderer>> = {}
async function loadRenderer(kind: DiagramKind): Promise<DiagramRenderer> {
  const cached = renderers[kind]
  if (cached) return cached
  let renderer: DiagramRenderer
  if (kind === 'mermaid') renderer = (await import('./mermaidAdapter')).renderMermaid
  else if (kind === 'echarts') renderer = (await import('./echartsAdapter')).renderEcharts
  else renderer = (await import('./chartjsAdapter')).renderChartjs
  renderers[kind] = renderer
  return renderer
}

interface Props { source: string; kind: DiagramKind; pending: boolean }
export function useDiagramRenderer(props: Props, target: Ref<HTMLElement | null>) {
  const dark = ref(document.documentElement.classList.contains('theme-dark'))
  const loading = ref(false)
  /** Empty = ok, 'load' = the renderer chunk could not be loaded, 'config' = invalid option. */
  const failure = ref<'' | 'load' | 'config'>('')
  const failed = computed(() => failure.value !== '')
  const handle = shallowRef<DiagramHandle | null>(null)
  let controller: AbortController | undefined
  let timer: ReturnType<typeof setTimeout> | undefined
  let loadRetryTimer: ReturnType<typeof setTimeout> | undefined
  let loadRetries = 0
  let observer: ResizeObserver | undefined
  let themeObserver: MutationObserver | undefined
  let stopped = false
  const dispose = () => {
    controller?.abort()
    handle.value?.destroy()
    handle.value = null
    target.value?.replaceChildren()
  }
  function resetLoadRetry(): void {
    clearTimeout(loadRetryTimer)
    loadRetryTimer = undefined
    loadRetries = 0
  }
  function scheduleLoadRetry(): void {
    if (stopped || loadRetries >= 1) return
    loadRetries += 1
    clearTimeout(loadRetryTimer)
    loadRetryTimer = setTimeout(() => {
      loadRetryTimer = undefined
      if (!stopped) void draw()
    }, 600)
  }
  async function draw() {
    dispose()
    failure.value = ''
    if (stopped || props.pending || !target.value || !target.value.clientWidth) { loading.value = false; return }
    const current = controller = new AbortController()
    const surface = document.createElement('div')
    surface.className = `diagram-surface diagram-${props.kind}`
    target.value.append(surface)
    const input = { element: surface, source: props.source, dark: dark.value, signal: current.signal }
    loading.value = true
    let renderer: DiagramRenderer
    try {
      renderer = await loadRenderer(props.kind)
    } catch {
      if (!current.signal.aborted) {
        surface.remove()
        failure.value = 'load'
        scheduleLoadRetry()
      }
      if (!current.signal.aborted) loading.value = false
      return
    }
    if (current.signal.aborted) return
    try {
      const result = await renderer(input)
      if (current.signal.aborted) result.destroy()
      else handle.value = result
    } catch {
      if (!current.signal.aborted) { surface.remove(); failure.value = 'config' }
    } finally {
      if (!current.signal.aborted) loading.value = false
    }
  }
  function schedule() {
    clearTimeout(timer)
    resetLoadRetry()
    dispose()
    failure.value = ''
    loading.value = !props.pending
    timer = setTimeout(() => { void draw() }, 100)
  }
  function retry() {
    if (failure.value === 'load') resetLoadRetry()
    schedule()
  }
  watch(() => [props.source, props.kind, props.pending, dark.value], schedule, { flush: 'post' })
  onMounted(async () => {
    themeObserver = new MutationObserver(() => { dark.value = document.documentElement.classList.contains('theme-dark') })
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] })
    await nextTick()
    if (stopped) return
    observer = new ResizeObserver(() => {
      if (handle.value) handle.value.resize()
      else if (!loading.value && !failed.value && !props.pending) schedule()
    })
    if (target.value) observer.observe(target.value)
    schedule()
  })
  onBeforeUnmount(() => {
    stopped = true
    clearTimeout(timer)
    clearTimeout(loadRetryTimer)
    themeObserver?.disconnect()
    observer?.disconnect()
    dispose()
  })
  return { loading, failed, failureKind: failure, handle, retry }
}
