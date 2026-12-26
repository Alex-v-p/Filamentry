import { HeadlineFacts, printHeadline } from './print-headline';

const NOW = Date.parse('2026-01-15T17:00:00Z');

const FACTS: HeadlineFacts = {
  state: 'idle',
  progressPct: null,
  finishAt: null,
  endedAt: null,
  isEndSeen: true,
  pausedUntil: null,
  nowMs: NOW,
};

// Times are shown in Brussels, one hour ahead of UTC in January.
const CASES: [string, Partial<HeadlineFacts>, string][] = [
  ['app not reached', { state: 'app_not_reached' }, 'Status unknown'],
  ['no printer', { state: 'no_printer' }, 'No printer connected'],
  [
    'paused until a time',
    { state: 'monitoring_paused', pausedUntil: '2026-01-15T18:26:00Z' },
    'Monitoring is paused until 19:26',
  ],
  [
    'paused until tomorrow',
    { state: 'monitoring_paused', pausedUntil: '2026-01-16T06:00:00Z' },
    'Monitoring is paused until tomorrow, 07:00',
  ],
  [
    'paused until turned on',
    { state: 'monitoring_paused' },
    'Monitoring is paused until you turn it on',
  ],
  ['nothing received', { state: 'connecting' }, 'Connecting to the printer'],
  ['no free connection', { state: 'no_free_connection' }, 'The printer has no free connection'],
  ['status lost', { state: 'status_lost' }, 'Status unknown'],
  ['unknown code', { state: 'unknown_code' }, 'State unknown'],
  ['preparing', { state: 'preparing' }, 'Getting ready to print'],
  ['printing', { state: 'printing', finishAt: '2026-01-15T18:01:00Z' }, 'Done about 19:01'],
  ['printing without a time', { state: 'printing' }, 'Printing'],
  [
    'finishing more than a day away',
    { state: 'printing', finishAt: '2026-01-17T08:43:00Z' },
    'Done about Sat 17 Jan, 09:43',
  ],
  ['paused at the printer', { state: 'paused' }, 'Paused, needs you'],
  ['failed with a percentage', { state: 'failed', progressPct: 51 }, 'Failed at 51 %'],
  ['failed, seen', { state: 'failed', endedAt: '2026-01-15T17:36:00Z' }, 'Failed at 18:36'],
  [
    'failed, end not seen',
    { state: 'failed', endedAt: '2026-01-15T17:36:00Z', isEndSeen: false },
    'Failed before 18:36',
  ],
  ['cancelled with a percentage', { state: 'cancelled', progressPct: 47 }, 'Cancelled at 47 %'],
  [
    'cancelled, end not seen',
    { state: 'cancelled', endedAt: '2026-01-15T17:52:00Z', isEndSeen: false },
    'Cancelled before 18:52',
  ],
  ['finished', { state: 'finished', endedAt: '2026-01-15T18:30:00Z' }, 'Finished at 19:30'],
  [
    'finished, end not seen',
    { state: 'finished', endedAt: '2026-01-15T21:10:00Z', isEndSeen: false },
    'Finished before 22:10',
  ],
  ['ended without contact', { state: 'ended_unknown' }, 'Ended, result unknown'],
  ['idle', {}, 'Idle'],
];

describe('the headline of the Printer page', () => {
  it.each(CASES)('%s', (_name, facts, headline) => {
    expect(printHeadline({ ...FACTS, ...facts })).toBe(headline);
  });
});
