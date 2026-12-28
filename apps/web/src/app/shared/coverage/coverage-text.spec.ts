import { PrintCoverage, coverageWords, durationWords, shortCoverageWords } from './coverage-text';

type Stretch = PrintCoverage['stretches'][number];

/** Brussels is one hour ahead of UTC in January. */
const at = (time: string) => `2026-01-15T${time}:00Z`;

const stretch = (
  kind: Stretch['kind'],
  from: string,
  to: string,
  reason: Stretch['reason'] = null,
): Stretch => ({ kind, began_at: at(from), ended_at: at(to), reason, looks: 0 });

const coverage = (changes: Partial<PrintCoverage> = {}): PrintCoverage => ({
  attempt_id: 'print',
  stretches: [stretch('checked', '17:00', '17:30')],
  checked: 42,
  expected: 61,
  percent: 69,
  missed: [],
  claim: 'of_print',
  paused_s: 0,
  pauses: 0,
  counted_until: at('17:31'),
  start_known: true,
  end_known: false,
  last_checked_at: at('17:30'),
  nothing_seen: false,
  reached_without_alert: 0,
  is_demo: false,
  ...changes,
});

/** One row per case of D7's table "What a percentage leaves out". */
const HEADLINES: [string, Partial<PrintCoverage>, string][] = [
  ['the model answered', {}, 'Checked 69 % of this print'],
  ['a pause', { claim: 'while_it_printed', percent: 98 }, 'Checked 98 % while it printed'],
  ['no status now', { claim: 'so_far', percent: 66 }, 'Checked 66 % so far'],
  ['the end not seen', { claim: 'until_last_status' }, 'Checked 69 % until 18:31, the last status'],
  ['the start not seen', { claim: 'since_first_status', percent: 97 }, 'Checked 97 % since 18:00'],
  ['not one picture', { percent: null, checked: 0 }, 'Not checked, no picture of 61'],
  ['never on, or no camera', { percent: null, checked: 0, expected: 0 }, 'Not checked'],
];

describe('the words of a coverage', () => {
  it.each(HEADLINES)('says it for %s', (_, changes, headline) => {
    expect(coverageWords(coverage(changes)).headline).toBe(headline);
  });

  it('names why pictures were not checked, with the time when it is one stretch', () => {
    const words = coverageWords(
      coverage({
        stretches: [stretch('not_checked', '17:16', '17:26', 'no_frame')],
        missed: [
          { reason: 'no_frame', count: 19 },
          { reason: 'model_timeout', count: 2 },
        ],
      }),
    );

    expect(words.count).toBe('42 of 61 pictures');
    expect(words.lines).toEqual([
      '19, no camera picture from 18:16 to 18:26',
      '2, the model answered too late',
    ]);
  });

  it.each([
    ['no_frame'],
    ['stale_frame'],
    ['frozen_frame'],
    ['unsupported_picture'],
    ['model_unavailable'],
    ['model_timeout'],
    ['invalid_reply'],
    ['not_run'],
    ['skipped'],
    ['not_on_yet'],
    ['detection_off'],
    ['ai_off'],
    ['no_picture_model'],
    ['watching_paused'],
    ['before_first_status'],
    ['sample_ai_only'],
  ] as const)('has words for %s', (reason) => {
    const [line] = coverageWords(coverage({ missed: [{ reason, count: 3 }] })).lines;

    expect(line).toMatch(/^3, \w/);
  });

  it('says since when detection is off', () => {
    const words = coverageWords(
      coverage({
        stretches: [stretch('not_checked', '17:32', '17:33', 'detection_off')],
        missed: [{ reason: 'detection_off', count: 1 }],
      }),
    );

    expect(words.lines).toEqual(['1, detection is off since 18:32']);
  });

  it('always names a pause', () => {
    const one = coverage({
      stretches: [stretch('paused', '17:24', '19:24'), stretch('checked', '19:24', '19:44')],
      claim: 'while_it_printed',
      pauses: 1,
      paused_s: 7200,
      end_known: true,
    });
    const now = coverage({
      stretches: [stretch('paused', '17:24', '17:31')],
      claim: 'while_it_printed',
      pauses: 1,
      paused_s: 420,
    });

    expect(coverageWords(one).lines).toEqual(['Paused, not checked: from 18:24 to 20:24, 2 h']);
    expect(coverageWords(now).lines).toEqual(['Paused, not checked since 18:24']);
    expect(coverageWords({ ...one, pauses: 4, paused_s: 2280 }).lines).toEqual([
      'Paused 4 times, 38 min together',
    ]);
  });

  it('says what is unknown and what was seen', () => {
    expect(coverageWords(coverage({ claim: 'so_far' })).lines).toEqual([
      'The print may have ended.',
    ]);
    expect(coverageWords(coverage({ claim: 'until_last_status' })).lines).toEqual([
      'When it ended is unknown',
    ]);
    expect(coverageWords(coverage({ nothing_seen: true })).lines).toEqual(['Nothing seen']);
    expect(coverageWords(coverage({ reached_without_alert: 1 })).lines).toEqual([
      'Something in 1 picture, too short for an alert.',
    ]);
  });

  it('keeps the pause in a short row', () => {
    const paused = coverage({ claim: 'while_it_printed', percent: 97, pauses: 1, paused_s: 7200 });

    expect(shortCoverageWords(paused)).toBe('Checked 97 % while it printed, paused 2 h');
    expect(shortCoverageWords(null)).toBe('Not checked');
  });

  it('writes a duration without empty parts', () => {
    expect([45, 600, 7200, 7500].map(durationWords)).toEqual([
      '45 s',
      '10 min',
      '2 h',
      '2 h 5 min',
    ]);
  });
});
