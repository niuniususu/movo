/**
 * Structured event emitted by A2UI `action.event` buttons.
 * `values` is the protocol payload sent back to the server in `[块提交]`.
 */
export interface A2uiActionEvent {
  actionKey: string
  values: {
    surfaceId: string
    sourceComponentId: string
    timestamp: string
    context: Record<string, unknown>
    userMessage?: string
  }
  /** Optional natural-language head typed by the author (becomes the follow-up prompt). */
  prompt: string
}

/** Legacy `[A2UI action] ...` text for historic cards without a server block. */
export function legacyA2uiActionText(event: A2uiActionEvent): string {
  const action: Record<string, unknown> = {
    name: event.actionKey,
    surfaceId: event.values.surfaceId,
    sourceComponentId: event.values.sourceComponentId,
    timestamp: event.values.timestamp,
    context: event.values.context,
  }
  if (event.values.userMessage !== undefined) action.userMessage = event.values.userMessage
  const head = event.prompt ? `[A2UI action] ${event.prompt}` : '[A2UI action]'
  return `${head}\n\n\`\`\`json\n${JSON.stringify({ version: '1.0', action })}\n\`\`\``
}
