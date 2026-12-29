import assert from 'node:assert/strict'
import test from 'node:test'
import { isRetiredBlockId } from '../src/blocks/retiredBlocks'

test('retires roadbook booking choice and receipt cards', () => {
  assert.equal(isRetiredBlockId('roadbook_booking_d938a97e'), true)
  assert.equal(isRetiredBlockId('roadbook_booking_done_ab12'), true)
})

test('keeps the roadbook progress card and other blocks visible', () => {
  assert.equal(isRetiredBlockId('roadbook_task_300664e6e080'), false)
  assert.equal(isRetiredBlockId('roadbook_plan_z9q4'), false)
  assert.equal(isRetiredBlockId('roadbook_config_z9q4'), false)
})

test('ignores empty and non-string ids', () => {
  assert.equal(isRetiredBlockId(''), false)
  assert.equal(isRetiredBlockId('   '), false)
  assert.equal(isRetiredBlockId(undefined), false)
  assert.equal(isRetiredBlockId(null), false)
})
