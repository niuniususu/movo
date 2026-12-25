// Public surface for the MOVO card registry.
// Importing this module also registers the built-in card types.
import './builtins'

export * from './types'
export {
  CARD_TYPE_PATTERN,
  MAX_CARD_TYPE_LENGTH,
  normalizeCardType,
  registerCard,
  registeredCardTypes,
  resolveCard,
  type CardDefinition,
  type CardParseContext,
  type CardParser,
} from './registry'
export { MAX_CARD_SOURCE_LENGTH, parseCardBlock } from './parseCardBlock'
export {
  MAX_CARD_TEXT,
  MAX_CHECKLIST_ITEMS,
  MAX_COMPARE_COLUMNS,
  MAX_COMPARE_ROWS,
  MAX_METRICS,
  MAX_RISK_ITEMS,
  normalizeRiskLevel,
  parseChecklistCard,
  parseCompareTableCard,
  parseMetricsCard,
  parseRiskListCard,
} from './parsers'
export { BUILTIN_CARD_VERSION, registerBuiltinCards } from './builtins'
export { default as MovoCardBlock } from './MovoCardBlock.vue'
