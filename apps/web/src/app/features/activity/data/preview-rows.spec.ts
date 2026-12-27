import { previewRows } from './preview-rows';
import { entry } from './test-entries';

const weighed = entry({
  items: [
    {
      kind: 'spool',
      id: 'white',
      name: 'White',
      code: 'W-02',
      facts: {},
      sentence: [],
      detail: [],
      is_gone: false,
      corrected_by_event_id: null,
    },
  ],
});

describe('the lines of the undo window', () => {
  it('shows the amount now and after', () => {
    const preview = {
      changes: {},
      facts: { amounts: [{ spool_id: 'white', net_g_before: '584.000', net_g_after: '566.000' }] },
    };

    expect(previewRows(weighed, preview)).toEqual([
      { label: 'Filament left', value: '584 g to 566 g' },
    ]);
  });

  it('never writes an unknown amount as 0', () => {
    const preview = { changes: { net_g: { from: '640', to: null, unit: 'g' } }, facts: {} };

    expect(previewRows(weighed, preview)).toEqual([
      { label: 'Filament left', value: '640 g to Unknown' },
    ]);
  });

  it('shows the finished line of a module instead of its raw values', () => {
    const preview = {
      changes: { muted: { from: true, to: false }, muted_until: { from: 'x', to: null } },
      facts: { detail: 'On again.' },
    };

    expect(previewRows(entry(), preview)).toEqual([{ label: '', value: 'On again.' }]);
  });

  it('shows one line per changed value', () => {
    const preview = { changes: { name: { from: 'Comb', to: 'Cable comb' } }, facts: {} };

    expect(previewRows(entry(), preview)).toEqual([
      { label: 'Name', value: 'Comb back to Cable comb' },
    ]);
  });
});
