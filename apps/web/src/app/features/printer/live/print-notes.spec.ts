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
});
