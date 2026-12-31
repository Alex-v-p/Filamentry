import { vi } from 'vitest';
import type { AttemptView, ResultEffect, SpoolEffect } from './api-types';
import { effectSentences, savedMessage, weighedIntro } from './words';

function spool(changes: Partial<SpoolEffect> = {}): SpoolEffect {
  return {
    spool: {
      spool_id: 'spool-a',
      label: 'Black A',
      code: 'B-01',
      material: 'PETG',
      colour_name: 'black',
      colour_hex: '#111111',
    },
    before_g: '183.000',
    after_g: '179.000',
    after_is_at_most: false,
    released_g: '0',
    over_by_g: null,
    new_plates_g: '5',
    is_held: false,
    ...changes,
  };
}

function effect(changes: Partial<ResultEffect> = {}): ResultEffect {
  return {
    spools: [spool()],
    is_saved_as: 'done',
    held_unknown_spool: false,
    plan: null,
    ...changes,
  };
}

const view = { owner_result: 'good', waiting_because: null } as AttemptView;
const message = {
  use: 'confirm' as const,
  name: 'Test clip',
  view,
  effect: effect(),
  isPhone: false,
};

it('says what a save does to a spool, and nothing it doesn’t know', () => {
  expect(effectSentences(effect(), false)).toEqual(['Black A goes from 183 g to 179 g.']);
  expect(
    effectSentences(effect({ spools: [spool({ after_g: null, before_g: null })] }), false),
  ).toEqual(['Black A stays Unknown.']);
});

it('says only that a result isn’t counted when it waits', () => {
  expect(effectSentences(effect({ is_saved_as: 'not_counted' }), false)).toHaveLength(1);
});

it('leaves the grams out of the message on a phone', () => {
  expect(savedMessage(message)).toBe('Test clip confirmed, Black A has 179 g left');
  expect(savedMessage({ ...message, isPhone: true })).toBe('Test clip confirmed');
});

it('says that a spool is held instead of an amount', () => {
  const held = effect({ spools: [spool({ is_held: true })] });

  expect(savedMessage({ ...message, effect: held })).toContain('can’t use Black A');
});

it('keeps "Don’t know yet" from reading as confirmed', () => {
  const open = { ...view, owner_result: 'unknown' } as AttemptView;

  expect(savedMessage({ ...message, view: open })).toBe('Saved, the result is still open');
});

it('dates both weighing introductions by the Brussels day and keeps today time-only', () => {
  vi.useFakeTimers();
  try {
    vi.setSystemTime(new Date('2026-01-15T23:05:00Z'));
    expect(weighedIntro('Black A', '2026-01-15T23:01:00Z', false)).toBe(
      'You weighed Black A at 00:01.',
    );
    expect(weighedIntro('Black A', '2026-01-15T11:21:00Z', false)).toBe(
      'Yesterday · You weighed Black A at 12:21.',
    );
    expect(weighedIntro('Black A', '2026-01-12T11:21:00Z', true)).toBe(
      'Mon 12 Jan · You weighed Black A at 12:21, while this print was running.',
    );
  } finally {
    vi.useRealTimers();
  }
});
