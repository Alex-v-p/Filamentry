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

  function weighingWith(plan: Record<string, unknown>) {
    const spool = { id: 'white', label: 'White' };
    const amounts = [{ spool, net_g_before: '584', net_g_after: '566', plan }];

    return previewRows(weighed, { changes: {}, facts: { amounts } }).at(-1);
  }

  it('says before an undo how short the plan gets, or that it still fits', () => {
    expect(weighingWith({ short_g: '12', at_least: false, still_fits: false })).toEqual({
      label: 'Your plan',
      value: 'White is then 12 g short',
    });
    expect(weighingWith({ short_g: null, still_fits: true, needs_g: '565' })?.value).toBe(
      'Still fits',
    );
    expect(weighingWith({ short_g: null, still_fits: null, needs_g: '565' })?.value).toBe(
      'Unknown for White',
    );
  });

  // `needs_g` leaves out a running plate and a print outside the plan, so no grams are spare.
  it('names no grams to spare while a plate of the plan is printing', () => {
    const plan = { short_g: null, still_fits: true, needs_g: '147', used_by: null };

    expect(weighingWith(plan)?.value).toBe('Still fits');
  });

  it('says which print outside the plan is using the spool', () => {
    const usedBy = { attempt_id: 'a', name: 'Two-tone label' };
    const plan = { short_g: null, still_fits: true, needs_g: '147', used_by: usedBy };

    expect(weighingWith(plan)?.value).toBe(
      'Still fits, but Two-tone label is using White. Weigh it after the print.',
    );
    expect(weighingWith({ ...plan, waste_missing: true })?.value).toBe(
      'Still fits, without colour-change waste, but Two-tone label is using White. ' +
        'Weigh it after the print.',
    );
  });

  it('shows the reserved total when an accepted plan is undone', () => {
    const preview = {
      changes: { reserved_g: { from: '1209', to: '0', unit: 'g' } },
      facts: { detail: 'No plan is accepted then. The sample plan was removed. Reserved.' },
    };

    expect(previewRows(entry({ action: 'plan.accepted' }), preview)).toEqual([
      { label: 'Reserved', value: '1,209 g to 0 g' },
      { label: '', value: 'No plan is accepted then. The sample plan was removed.' },
    ]);
  });
});
