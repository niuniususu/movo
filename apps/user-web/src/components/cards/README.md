# MOVO cards

Structured, theme-aware business cards for assistant messages.

## Syntax

The model (or a host) emits a fenced block whose info string is `movo-card`
and whose body is one JSON object:

````markdown
```movo-card
{
  "cardType": "risk-list",
  "title": "合同风险清单",
  "subtitle": "采购合同条款审查",
  "items": [
    {
      "level": "high",
      "clause": "第5.2条",
      "issue": "……",
      "suggestion": "……"
    }
  ],
  "note": "审查说明"
}
```
````

`AssistantMarkdownTree.ts` parses the fence with `parseCardBlock()` and renders
`MovoCardBlock.vue`. Invalid JSON, an unregistered `cardType` or an invalid
payload makes `parseCardBlock()` return `null`; the fence then falls through to
the normal code block, so bad model output never breaks the message.
`movo-visual` rendering is untouched.

`cardType` is normalized to lower case. `title`, `subtitle`, `note` and
`version` are optional; `version` in the rendered block is the registry
version (currently `1.0.0` for built-ins), not the model's value.

## Built-in card types

| cardType | Payload |
| --- | --- |
| `metrics` | `items[]`: `{ label, value?, unit?, detail?, tone? }`; `tone` = `neutral` / `positive` / `warning` / `critical` |
| `checklist` | `items[]`: `{ label, detail?, checked? }` |
| `risk-list` | `items[]`: `{ level: "high" \| "medium" \| "low", clause, issue, suggestion }` |
| `compare-table` | `columns[]`: string or `{ key, label, align? }`; `rows[]`: object keyed by column key or array in column order |

Limits: 12 metrics, 40 checklist items, 24 risks, 8 columns, 30 rows. Text is
trimmed and capped (title 160, subtitle 240, body 500, table cell 300).
Strings are rendered with Vue text interpolation only (never `v-html`).
`risk-list` accepts common aliases for levels (`critical`, `高风险`, `中风险`,
`低风险`, …); an unknown level rejects the card.

### Examples

```json
{"cardType":"metrics","title":"关键指标","items":[{"label":"营收","value":"1,234","unit":"万元","tone":"positive","detail":"同比增长 12%"},{"label":"逾期率","value":"3.2","unit":"%","tone":"warning"}]}
```

```json
{"cardType":"checklist","title":"签约前核对","items":[{"label":"主体资格","checked":true,"detail":"营业执照已核验"},{"label":"授权文件","checked":false}]}
```

```json
{"cardType":"compare-table","title":"方案对比","columns":[{"key":"item","label":"对比项"},{"key":"a","label":"方案 A"},{"key":"b","label":"方案 B","align":"right"}],"rows":[{"item":"价格","a":"100 万","b":"120 万"},["周期","30 天","45 天"]]}
```

## Extending

`registerCard(cardType, { component, version, parse, description? })` adds or
replaces a card type. `parse(raw, { cardType, version })` validates and
normalizes the raw JSON and returns the object passed to the component as
`card`; return `null` to reject. Invalid type names, missing components,
missing versions and non-function parsers throw at registration time.

```ts
import { registerCard } from '@movo-user-web/components/cards'
import StatStrip from './StatStrip.vue'

registerCard('stat-strip', {
  component: StatStrip,
  version: '1.0.0',
  parse: (raw, context) => Array.isArray(raw.items)
    ? { cardType: context.cardType, version: context.version, items: raw.items.map(String) }
    : null,
})
```

Register extension cards once at startup, before messages render. The
`card` prop of a custom component is whatever its `parse` returned.

## Normalized events

The same envelope is the contract for `card` on normalized chat events
(events SDK): `{ cardType, title?, subtitle?, note?, ...payload }`.
`parseCardBlock(JSON.stringify(card))` (or passing the object to
`MovoCardBlock`) renders it with the same registry, so backend card
definitions and fence cards cannot drift.

## Theming

All colours and the radius/shadow come from the multi-theme `--mv-*` tokens
with light fallbacks, e.g. `var(--mv-surface, #ffffff)`,
`var(--mv-text, #172033)`, `var(--mv-border, #e2e8f0)`,
`var(--mv-brand, #2563eb)`, plus optional semantic tokens
`--mv-success`, `--mv-warning`, `--mv-danger`. No component uses fixed
colours outside these fallbacks.

## Verify

From `apps/user-web` (esbuild is a transitive dependency under pnpm):

```powershell
node node_modules/.pnpm/esbuild@0.21.5/node_modules/esbuild/bin/esbuild src/components/cards/__tests__/cards.test.ts --bundle --platform=node --format=esm --loader:.vue=text --outfile=.tmp-cards-test.mjs
node .tmp-cards-test.mjs
```

The test includes the verbatim `risk-list` JSON produced by the
`contract-review` business agent for a four-clause procurement contract.
