import type { AlertData, PrinterPageData } from './page-types';
import { PAGE } from './page-testing';
import { NoteInput, printNotes } from './print-notes';

const NOW = Date.parse('2026-01-15T17:26:00Z');

function alert(category: string, changes: Partial<AlertData> = {}): AlertData {
  return {
    id: category,
    category,
    state: 'open',
    answer: null,
    title: 'Possible loose strands',
    detail: '',
    started_at: '2026-01-15T17:21:00Z',
    evidence: { before_c: 235, nozzle_c: 205 },
    ...changes,
  } as AlertData;
}

const RUNNING: PrinterPageData = {
  ...PAGE,
  state: 'printing',
  headline: {} as PrinterPageData['headline'],
};

const INPUT: NoteInput = { page: RUNNING, state: 'printing', alerts: [], nowMs: NOW };

describe('the notes of a running print', () => {
  it('gives no note for a problem seen in one picture only', () => {
    const alerts = [{ alert: alert('visual_failure'), pictures: 1 }];

    expect(printNotes({ ...INPUT, alerts })).toEqual([]);
  });

  it('drops the note of a problem that the owner answered with "Looks fine"', () => {
    const alerts = [{ alert: alert('visual_failure', { answer: 'dismissed' }), pictures: 2 }];

    expect(printNotes({ ...INPUT, alerts })).toEqual([]);
  });

  it('puts the error, the problem and the sudden change under each other', () => {
    const page = { ...RUNNING, error_code: '1234' };
    const alerts = [
      { alert: alert('temperature'), pictures: 0 },
      { alert: alert('visual_failure'), pictures: 2 },
    ];

    expect(printNotes({ ...INPUT, page, alerts }).map((note) => note.id)).toEqual([
      'error',
      'visual_failure',
      'temperature',
    ]);
  });

  it('lets a lost contact stand alone and take the drop in', () => {
    const page = {
      ...RUNNING,
      error_code: '1234',
      last_known: { received_at: '2026-01-15T17:21:00Z' } as PrinterPageData['last_known'],
    };
    const alerts = [{ alert: alert('temperature'), pictures: 0 }];
    const notes = printNotes({ ...INPUT, page, state: 'status_lost', alerts });

    expect(notes).toHaveLength(1);
    expect(notes[0].body).toContain('the nozzle had dropped 30 °C to 205 °C');
    expect(notes[0].body).not.toContain('camera still works');
  });

  it('gives no note once the print ended, although the camera alert is still open', () => {
    const page = { ...RUNNING, error_code: '1234' };
    const alerts = [{ alert: alert('visual_failure'), pictures: 2 }];

    for (const state of ['failed', 'finished', 'cancelled', 'ended_unknown'] as const) {
      expect(printNotes({ ...INPUT, page, state, alerts })).toEqual([]);
    }
  });

  it('says that the printer still reports printing only while it does', () => {
    const alerts = [{ alert: alert('visual_failure'), pictures: 2 }];
    const bodyIn = (state: NoteInput['state']) => printNotes({ ...INPUT, state, alerts })[0].body;

    expect(bodyIn('printing')).toContain('still reports printing');
    expect(bodyIn('no_free_connection')).not.toContain('still reports printing');
    expect(bodyIn('paused')).not.toContain('still reports printing');
  });
});

describe('the note when status and camera are both lost', () => {
  function lostWith(camera: object): PrinterPageData {
    return {
      ...RUNNING,
      last_known: { received_at: '2026-01-15T17:31:00Z' } as PrinterPageData['last_known'],
      printer: { camera } as PrinterPageData['printer'],
    };
  }

  const GONE = { state: 'stale', frozen: false, received_at: '2026-01-15T17:31:00Z' };

  const ALERTS = [{ alert: alert('visual_failure'), pictures: 2 }];

  it('says so, and takes the possible problem and the later finish in', () => {
    const moved = alert('finish_shifted', {
      evidence: { reference_at: '2026-01-15T18:01:00Z', finish_at: '2026-01-15T18:16:00Z' },
    });
    const notes = printNotes({
      ...INPUT,
      page: lostWith(GONE),
      state: 'status_lost',
      alerts: [...ALERTS, { alert: moved, pictures: 0 }],
    });

    expect(notes).toHaveLength(1);
    expect(notes[0].heading).toBe('No contact with the printer since 18:31');
    expect(notes[0].body).toContain('Both the status and the camera are gone.');
    expect(notes[0].body).toContain('The last two pictures showed possible loose strands');
    expect(notes[0].body).toContain('from 19:01 to 19:16');
  });

  it('counts from the last picture when the camera went later', () => {
    const page = lostWith({ ...GONE, received_at: '2026-01-15T17:40:00Z' });
    const [note] = printNotes({ ...INPUT, page, state: 'status_lost' });

    expect(note.heading).toContain('18:40');
  });

  it('doesn’t call a camera gone that works or that the printer hasn’t got', () => {
    for (const camera of [
      { ...GONE, state: 'fresh' },
      { state: 'unsupported', frozen: false, received_at: null },
    ]) {
      const page = lostWith(camera);
      const [note] = printNotes({ ...INPUT, page, state: 'status_lost', alerts: ALERTS });

      expect(note.heading).toBe('The printer stopped sending its status at 18:31');
      expect(note.body).toContain('2 pictures showed possible loose strands');
    }
  });
});
