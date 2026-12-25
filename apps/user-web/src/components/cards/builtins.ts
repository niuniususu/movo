import ChecklistCard from './ChecklistCard.vue'
import CompareTableCard from './CompareTableCard.vue'
import MetricsCard from './MetricsCard.vue'
import RiskListCard from './RiskListCard.vue'
import { parseChecklistCard, parseCompareTableCard, parseMetricsCard, parseRiskListCard } from './parsers'
import { registerCard } from './registry'

export const BUILTIN_CARD_VERSION = '1.0.0'

let installed = false

/** Idempotent: register the four built-in card types. */
export function registerBuiltinCards(): void {
  if (installed) return
  installed = true
  registerCard('metrics', {
    component: MetricsCard,
    version: BUILTIN_CARD_VERSION,
    parse: parseMetricsCard,
    description: '指标网格：label / value / unit / detail / tone',
  })
  registerCard('checklist', {
    component: ChecklistCard,
    version: BUILTIN_CARD_VERSION,
    parse: parseChecklistCard,
    description: '核对清单：label / detail / checked',
  })
  registerCard('risk-list', {
    component: RiskListCard,
    version: BUILTIN_CARD_VERSION,
    parse: parseRiskListCard,
    description: '风险清单：level / clause / issue / suggestion',
  })
  registerCard('compare-table', {
    component: CompareTableCard,
    version: BUILTIN_CARD_VERSION,
    parse: parseCompareTableCard,
    description: '对比表格：columns / rows',
  })
}

registerBuiltinCards()
