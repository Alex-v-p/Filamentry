import type { ResultEffect } from './api-types';
import { planMessage, planSentences, stillToDo } from './plan-words';

type Plan = NonNullable<ResultEffect['plan']>;

function effect(changes: Partial<Plan> = {}): ResultEffect {
  return {
    spools: [],
    is_saved_as: 'done',
    held_unknown_spool: false,
    plan: {
      at_most: [],
      has_plan: true,
      not_sure_because_of: [],
      pieces: null,
      short: [],
      still_fits: true,
      waiting_for_fit: [],
      waste_missing: false,
      without_filament: [],
      ...changes,
    },
  };
}

it('never says a plain "still fits" when something isn’t sure', () => {
  expect(planSentences(effect())).toEqual(['Your plan still fits.']);
  expect(planMessage(effect({ waste_missing: true }))).toContain('without colour-change waste');
  expect(planMessage(effect({ at_most: ['Black A'] }))).toContain('may hold less');
});

it('says that it can’t tell instead of that the plan fits', () => {
  expect(planSentences(effect({ still_fits: null }))).toEqual([
    'Whether your plan still fits is unknown.',
  ]);
  expect(planMessage(effect({ still_fits: null }))).toBeNull();
});

it('says nothing about a plan when no accepted plan has the print', () => {
  const pieces = {
    project_id: 'project-1',
    project_name: 'NAS enclosure',
    pieces_ready: 9,
    pieces_needed: 14,
    plates_unknown: 0,
    back_to_print: null,
  };
  const found = effect({ has_plan: false, still_fits: null, pieces });

  expect(planSentences(found)).toEqual([
    '9 of 14 pieces.',
    'How many pieces go back to “still to print” is unknown.',
  ]);
  expect(planMessage(found)).toBeNull();
  expect(stillToDo(found)).toBeNull();
});
