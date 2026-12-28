import { PrintCoverage } from '../../../shared/coverage/coverage-text';
import { CameraCheck, cameraCheckText } from './camera-check';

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
  checked: 59,
  expected: 61,
  percent: 97,
  missed: [],
  claim: 'of_print',
  paused_s: 0,
  pauses: 0,
  counted_until: at('17:31'),
  start_known: true,
  end_known: false,
  last_checked_at: at('17:30'),
  nothing_seen: true,
  reached_without_alert: 0,
  is_demo: false,
  ...changes,
});

const CHECK: CameraCheck = {
  unavailable: null,
  possible: null,
  coverage: coverage(),
  isStatusFresh: true,
};

const POSSIBLE = { what: 'Possible loose strands', at: at('17:31') };

const GAP = stretch('not_checked', '17:16', '17:26', 'no_frame');

const CASES: [string, Partial<CameraCheck>, string | null][] = [
  ['nothing seen', {}, 'Checked 97 % of this print, nothing seen.'],
  [
    'paused now',
    {
      coverage: coverage({
        stretches: [stretch('paused', '17:24', '17:31')],
        claim: 'while_it_printed',
        pauses: 1,
        paused_s: 420,
      }),
    },
    'Checked 97 % while it printed. Paused, not checked since 18:24.',
  ],
  [
    'a gap and an alert',
    { coverage: coverage({ percent: 69, stretches: [GAP] }), possible: POSSIBLE },
    'Checked 69 % of this print. Not checked from 18:16 to 18:26, there was no picture. Possible loose strands at 18:31.',
  ],
  [
    'more than two gaps',
    { coverage: coverage({ percent: 50, stretches: [GAP, GAP, GAP] }) },
    'Checked 50 % of this print. Not checked 3 times, 30 min together.',
  ],
  [
    'without a fresh status',
    { coverage: coverage({ percent: 66, claim: 'so_far' }), isStatusFresh: false },
    'Checked 66 % so far, nothing seen. The print may have ended.',
  ],
  [
    'turned off',
    {
      coverage: coverage({
        stretches: [stretch('not_checked', '17:32', '17:33', 'detection_off')],
      }),
    },
    'Not checked since 18:32. Detection was turned off.',
  ],
  ['detection off', { unavailable: 'detection_off' }, 'Not checked, detection is off.'],
  ['AI off', { unavailable: 'ai_off' }, 'Not checked, AI is off.'],
  ['AI silent', { unavailable: 'ai_silent' }, 'Not checked now. The AI computer doesn’t answer.'],
  [
    'no coverage, a possible problem',
    { coverage: null, possible: POSSIBLE },
    'Possible loose strands at 18:31.',
  ],
  ['no coverage, nothing known', { coverage: null }, null],
];

describe('the camera check line', () => {
  it.each(CASES)('%s', (_name, check, text) => {
    expect(cameraCheckText({ ...CHECK, ...check })).toBe(text);
  });
});
