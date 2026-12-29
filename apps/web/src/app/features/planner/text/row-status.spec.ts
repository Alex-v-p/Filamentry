import { RowStatus, rowStatusView } from './row-status';

describe('rowStatusView', () => {
  const rows: [RowStatus, string][] = [
    [{ code: 'failed' }, 'Failed'],
    [{ code: 'partly_good', good: 1, of: 2 }, 'Partly good, 1 of 2'],
    [{ code: 'cancelled' }, 'Cancelled'],
    [{ code: 'to_confirm' }, 'Confirm print'],
    [{ code: 'printing', percent: 24 }, 'Printing, 24 %'],
    [{ code: 'printing', percent: null }, 'Printing'],
    [{ code: 'finished' }, 'Finished'],
    [{ code: 'left_out_by_you' }, 'Left out by you'],
    [{ code: 'no_estimate' }, 'No estimate'],
    [{ code: 'waiting_for_slice' }, 'Waiting for a new slice'],
    [{ code: 'needs_slice' }, 'Needs a new slice'],
    [{ code: 'old_estimate' }, 'Old estimate, slice again'],
    [{ code: 'not_confirmed' }, 'Shape not checked, confirm it'],
    [{ code: 'waits_for_weight', spool: 'Black B' }, 'Black B waits for a weight'],
    [{ code: 'spool_in_use', spool: 'White' }, 'White is in use'],
    [{ code: 'no_spool', colour: 'Red' }, 'No red spool'],
    [{ code: 'misses_deadline' }, 'Doesn’t fit before the deadline'],
    [{ code: 'short', spool: 'White', grams: 16, atLeast: false }, 'White is 16 g short'],
    [{ code: 'short', spool: 'White', grams: 16, atLeast: true }, 'At least 16 g short on White'],
    [{ code: 'plate_not_planned', plate: '02' }, '02 isn’t planned'],
    [{ code: 'waits_for_fit', plates: ['01'] }, 'Waits for the fit check of plate 01'],
    [
      { code: 'waits_for_fit', plates: ['01', '02'] },
      'Waits for the fit check of plates 01 and 02',
    ],
    [{ code: 'not_found' }, 'Still looking for a place'],
    [{ code: 'planned' }, 'Planned'],
  ];

  it.each(rows)('says %o', (status, words) => {
    expect(rowStatusView(status).words).toBe(words);
  });
});
