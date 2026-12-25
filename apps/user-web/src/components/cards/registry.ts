import type { Component } from 'vue'
import type { CardBlock, CardBlockBase } from './types'

export interface CardParseContext {
  cardType: string
  version: string
}

export type CardParser<T extends CardBlockBase = CardBlock> = (
  raw: Record<string, unknown>,
  context: CardParseContext,
) => T | null

export interface CardDefinition<T extends CardBlockBase = CardBlock> {
  /** Vue component that renders the card body. Receives `{ card: T }`. */
  component: Component
  /** Schema/renderer version this registration implements. */
  version: string
  /** Validates and normalizes raw JSON into a renderable card. */
  parse: CardParser<T>
  description?: string
}

export const CARD_TYPE_PATTERN = /^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$/
export const MAX_CARD_TYPE_LENGTH = 40

const REGISTRY = new Map<string, CardDefinition<CardBlockBase>>()

export function normalizeCardType(value: unknown): string {
  return typeof value === 'string' ? value.trim().toLowerCase() : ''
}

/**
 * Register (or replace) a card type. Call it once at startup for each
 * extension card; later registrations win.
 */
export function registerCard<T extends CardBlockBase>(cardType: string, definition: CardDefinition<T>): void {
  const type = normalizeCardType(cardType)
  if (!type || type.length > MAX_CARD_TYPE_LENGTH || !CARD_TYPE_PATTERN.test(type)) {
    throw new Error(`Invalid card type "${String(cardType)}": use kebab-case starting with a letter`)
  }
  if (!definition || !definition.component) {
    throw new Error(`Card "${type}" must provide a component`)
  }
  if (typeof definition.parse !== 'function') {
    throw new Error(`Card "${type}" must provide a parse function`)
  }
  const version = typeof definition.version === 'string' ? definition.version.trim() : ''
  if (!version) throw new Error(`Card "${type}" must provide a version`)
  REGISTRY.set(type, { ...definition, version })
}

export function resolveCard(cardType: string): CardDefinition<CardBlockBase> | undefined {
  return REGISTRY.get(normalizeCardType(cardType))
}

export function registeredCardTypes(): string[] {
  return [...REGISTRY.keys()]
}
