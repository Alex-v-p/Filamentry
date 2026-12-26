import { CameraCheck, Coverage, cameraCheckText } from './camera-check';

const COVERAGE: Coverage = {
  percent: 97,
  gaps: [],
  gapMinutes: 0,
  pause: null,
  stoppedSince: null,
};

const CHECK: CameraCheck = {
  unavailable: null,
  possible: null,
  coverage: COVERAGE,
  isStatusFresh: true,
};

// Brussels is one hour ahead of UTC in January.
const POSSIBLE = { what: 'Possible loose strands', at: '2026-01-15T17:31:00Z' };
const GAP = { from: '2026-01-15T17:16:00Z', to: '2026-01-15T17:26:00Z' };

const CASES: [string, Partial<CameraCheck>, string | null][] = [
  ['nothing seen', {}, 'Checked 97 % of this print, nothing seen.'],
  [
    'after a pause',
    {
      coverage: {
        ...COVERAGE,
        percent: 98,
        pause: { from: '2026-01-15T17:24:00Z', to: '2026-01-15T19:24:00Z' },
      },
    },
    'Checked 98 % while it printed, nothing seen. Paused, not checked from 18:24 to 20:24.',
  ],
  [
    'paused now',
    {
      coverage: {
        ...COVERAGE,
        percent: 96,
        pause: { from: '2026-01-15T17:24:00Z', to: null },
      },
    },
    'Checked 96 % while it printed. Paused, not checked since 18:24.',
  ],
  [
    'a gap and an alert',
    { coverage: { ...COVERAGE, percent: 69, gaps: [GAP] }, possible: POSSIBLE },
    'Checked 69 % of this print. Not checked from 18:16 to 18:26, there was no picture. Possible loose strands at 18:31.',
  ],
  [
    'more than two gaps',
    { coverage: { ...COVERAGE, percent: 50, gaps: [GAP, GAP, GAP, GAP], gapMinutes: 38 } },
    'Checked 50 % of this print. Not checked 4 times, 38 min together.',
  ],
  [
    'without a fresh status',
    {
      coverage: { ...COVERAGE, percent: 62, gaps: [GAP] },
      possible: POSSIBLE,
      isStatusFresh: false,
    },
    'Checked 62 % so far. Not checked from 18:16 to 18:26, there was no picture. The print may have ended. Possible loose strands at 18:31.',
  ],
  [
    'stopped for a reason',
    {
      coverage: {
        ...COVERAGE,
        stoppedSince: { at: '2026-01-15T17:24:00Z', reason: 'There is no camera picture.' },
      },
    },
    'Not checked since 18:24. There is no camera picture.',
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
