import type { InboxDetail } from '../data/alert-types';
import { factsOf } from './alert-facts';

/** Brussels is one hour ahead of UTC in January. */
const at = (time: string) => `2026-01-15T${time}:00Z`;

const alert = (changes: Partial<InboxDetail>) =>
  ({
    category: 'camera_interrupted',
    action: null,
    facts: {},
    subjects: [{ kind: 'attempt', id: 'print', name: 'Two-tone label', code: null }],
    shown_periods: [{ started_at: at('17:16'), ended_at: at('17:26'), unwatched: [] }],
    started_at: at('17:16'),
    result_noted: null,
    ...changes,
  }) as InboxDetail;

const values = (changes: Partial<InboxDetail>) =>
  factsOf(alert(changes)).rows.map(({ name, value }) => `${name}: ${value}`);

/** One test per kind of board C19. */
describe('the facts of an alert', () => {
  it('gives each period of an outage and what ran', () => {
    expect(values({})).toEqual(['Lost: 18:16 to 18:26, 10 min', 'During: Two-tone label']);
  });

  it('names both periods of an outage that came back', () => {
    const periods = [
      { started_at: at('17:16'), ended_at: at('17:26'), unwatched: [] },
      { started_at: at('17:31'), ended_at: null, unwatched: [] },
    ];

    expect(values({ shown_periods: periods }).slice(0, 2)).toEqual([
      'First time: 18:16 to 18:26, 10 min',
      'Now: Since 18:31',
    ]);
  });

  it('says that a lost status tells nothing about the print', () => {
    expect(factsOf(alert({ category: 'telemetry_interrupted' })).notes[0]).toContain(
      'doesn’t tell whether a print stopped',
    );
  });

  it('gives the temperatures', () => {
    const facts = { before_c: 235, nozzle_c: 205 };

    expect(values({ category: 'temperature', facts })).toEqual([
      'Before: 235 °C',
      'Lowest seen: 205 °C',
      'Cause: Unknown',
    ]);
  });

  it('never gives an unknown value as 0', () => {
    expect(values({ category: 'print_finished', facts: {} })).toContain('Took: Unknown');
  });

  it.each([
    ['printer_failure', 'Filament used: Unknown'],
    ['needs_attention', 'Why: Not said by the printer'],
    ['print_ended_unknown', 'Seen idle: Unknown'],
    ['print_cancelled', 'Counted as failed: No'],
  ] as const)('has its row for %s', (category, row) => {
    expect(values({ category })).toContain(row);
  });

  it.each(['printer_failure', 'print_finished', 'print_cancelled'] as const)(
    'no longer calls the filament of %s unknown once the result is noted',
    (category) => {
      expect(values({ category, result_noted: 'failed' })).toContain(
        'Filament used: In your noted result',
      );
    },
  );

  it('shows how the finish moved', () => {
    const facts = {
      finishes: [{ finish_at: at('18:01') }, { finish_at: at('18:16') }],
      fits: true,
    };

    expect(values({ category: 'finish_shifted', facts })).toEqual([
      'First expected: 19:01',
      'Now: 19:16',
      'Effect: None',
    ]);
  });

  it('shows how short a spool is, and after what a reminder comes', () => {
    const facts = { short_g: '16.00', plates: [{ name: 'Plate 09' }] };

    expect(values({ category: 'low_stock', action: 'see_fixes', facts })).toEqual([
      'Short by: 16 g',
      'Doesn’t fit: Plate 09',
    ]);
    expect(values({ category: 'low_stock', action: 'weigh_spool' })).toEqual([
      'After: Two-tone label',
    ]);
  });
});
