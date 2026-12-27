import type { components } from '../../../core/api/generated/api';
import { settingsView } from '../testing';
import { planQuestion } from './plan-effect';

type Effect = components['schemas']['SettingsPlanEffect'];

const PLATE = {
  plate_id: 'plate-2',
  number: '02',
  name: 'Four-bay gauge',
  has_copies: false,
  copy_number: 1,
} as Effect['plate'];

function effect(changes: Partial<Effect> = {}): Effect {
  return {
    reason: 'swap_hours',
    plate: PLATE,
    swap_at: '2026-01-16T20:13:00Z',
    starts_at: '2026-01-16T20:28:00Z',
    ends_at: '2026-01-15T23:33:00Z',
    is_tentative: false,
    ...changes,
  };
}

describe('what saved settings mean for the accepted plan', () => {
  it('names the moment the plan needs you, and offers a new one', () => {
    expect(planQuestion(settingsView(), effect())).toMatchObject({
      title: 'Your accepted plan needs you at 21:13 on Friday',
      go: 'Make a new plan',
      path: '/planner',
    });
  });

  it('leads to the rules when no new plan is possible overnight', () => {
    const never = [{ plate_id: 'plate-4', number: '04', name: 'Frame' }];
    const question = planQuestion(
      settingsView({ never_fit: never }),
      effect({ reason: 'prints_at_night' }),
    );

    expect(question.path).toBe('/planner/rules');
    expect(question.paragraphs[0]).toContain('at 00:33 on Friday');
    expect(question.paragraphs[1]).toContain('04 Frame');
  });
});
