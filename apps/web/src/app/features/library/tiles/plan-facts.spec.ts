import { facts, model, standing } from '../data/library-testing';
import { factsLine } from './facts-line';
import { planWarnings } from './plan-warning';
import { statusLine } from './status-line';

const NOW = Date.parse('2026-01-15T17:16:00Z');

const whole = model({ standing: standing({ needed_parts: 7 }) });

const build = {
  project_id: 'project-1',
  is_finished: false,
  pieces_ready: 6,
  pieces_needed: 14,
  plates_unknown: 0,
  times_built: 0,
};

const words = (groups: Parameters<typeof facts>[0], shown = whole) =>
  statusLine(shown, facts(groups), { nowMs: NOW })?.words;

describe('the plan on a tile', () => {
  it.each([
    [{ next_start_at: '2026-01-15T18:16:00Z' }, 'Planned tonight at 19:16'],
    [
      { next_start_at: '2026-01-15T18:16:00Z', is_tentative: true },
      'Planned about tonight at 19:16',
    ],
    [{ next_start_at: null }, 'Planned, time unknown'],
  ])('says %o', (plan, expected) => {
    expect(words({ plan }, model())).toBe(expected);
  });

  it.each([
    [build, 'a bar', '6 of 14 pieces ready'],
    [
      { ...build, plates_unknown: 1 },
      'unknown plates',
      '6 of 14 pieces ready, unknown for 1 plate',
    ],
    [{ ...build, is_finished: true, times_built: 2 }, 'a finished build', 'Built twice'],
  ])('shows the build: %#, %s', (pieces, _, expected) => {
    expect(words({ pieces })).toBe(expected);
  });

  it('puts a failed part before the bar, and counts the pieces on the facts line', () => {
    const failed = model({ standing: standing({ needed_parts: 7, parts_failed: 2 }) });

    expect(words({ pieces: build }, failed)).toBe('2 parts failed');
    expect(
      factsLine(failed, facts({ pieces: build }), { nowMs: NOW, context: 'normal' }),
    ).toContain('6 of 14 pieces');
  });

  it('names the spools that a print outside the plan keeps', () => {
    const spools = [
      { spool_id: 'a', label: 'Black A', code: null },
      { spool_id: 'b', label: 'White', code: null },
    ];
    const used = {
      print: { attempt_id: 'attempt-1', name: 'the label', end: 'running' as const },
      spools,
      is_confirmed: false,
    };

    expect(planWarnings(facts({ plan: { spools_in_use: [used] } }))).toEqual([
      'The label is using Black A and White. Weigh them after it.',
    ]);
  });
});
