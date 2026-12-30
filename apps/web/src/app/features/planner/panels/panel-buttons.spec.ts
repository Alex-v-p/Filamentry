import type { PanelView } from '../data/page-types';
import { panelButtons } from './panel-buttons';

const panel = (code: PanelView['code'], more: Partial<PanelView> = {}): PanelView => ({
  code,
  title: 'A title',
  sentences: [],
  plates: [],
  spools: [],
  attempt_id: null,
  proposal_id: null,
  planned_at: null,
  ends_before_at: null,
  ends_now_at: null,
  offer: null,
  facts: {},
  ...more,
});

const texts = (view: PanelView) => panelButtons(view).map((button) => button.text);

describe('panelButtons', () => {
  const spool = { spool_id: 's', label: 'Black C', code: null, colour_hex: null };

  it('accepts the change after weighing only when the server offers one', () => {
    const short = panel('change_after_weighing', { spools: [spool] });

    expect(texts({ ...short, offer: 'o' })).toEqual(['Accept change', 'Keep my plan']);
    expect(texts(short)).toEqual(['See what you can do', 'Keep my plan']);
  });

  const plate = {
    run_id: 'r',
    plate_id: 'p',
    project_id: 'box',
    project_name: 'Box',
    model_id: 'm',
    number: '03',
    name: 'Rails',
    part_names: [],
    copy_number: 1,
    has_copies: false,
    try_number: 1,
    is_demo: false,
  };

  it('leads to where it can be solved', () => {
    const old = panel('estimate_not_current', { plates: [plate], facts: { state: 'old' } });
    const open = panel('estimate_not_current', {
      plates: [plate],
      facts: { state: 'not_confirmed' },
    });
    const missed = panel('did_it_start', {
      plates: [plate],
      planned_at: '2026-01-15T18:00:00Z',
    });

    expect(panelButtons(old)[0]).toMatchObject({
      link: '/add',
      query: { plate: 'p', model: 'm' },
    });
    expect(panelButtons(open)[0].command).toEqual({ kind: 'check_figures', plates: [plate] });
    expect(panelButtons(panel('figures_to_confirm', { plates: [plate] }))[0].command).toEqual({
      kind: 'check_figures',
      plates: [plate],
    });
    expect(panelButtons(missed)[0].command).toEqual({ kind: 'mark_started', runId: 'r' });
    expect(panelButtons(panel('print_outside_linked', { attempt_id: 'a' }))[0].link).toBe(
      '/printer/prints/a',
    );
    expect(panelButtons(panel('which_spool', { attempt_id: 'a' }))[0].link).toBe(
      '/printer/prints/a',
    );
    expect(panelButtons(panel('which_spool', { facts: { slot: 4 } }))[0].link).toBe(
      '/filament/slots/4',
    );
  });

  it('never offers to start a print', () => {
    const outside = panel('print_outside', { attempt_id: 'a' });
    const knownPlate = panel('print_outside_linked', { attempt_id: 'a' });

    expect(texts(knownPlate)).toEqual(['Open the print', 'Leave it out of the plan']);
    expect(panelButtons(knownPlate)[1].command).toEqual({ kind: 'leave_outside', attemptId: 'a' });
    expect(texts(outside)).toEqual(['Link to a plate', 'Leave it out of the plan']);
    expect(panelButtons(outside).map((button) => button.command)).toEqual([
      { kind: 'link_print', attemptId: 'a' },
      { kind: 'leave_outside', attemptId: 'a' },
    ]);
  });

  it('lets the owner decide about a filename match even without an end time', () => {
    const view = panel('end_unknown', { attempt_id: 'a', facts: { filename_match: true } });
    expect(texts(view)).toEqual([
      'Enter when it ends',
      'Link to a plate',
      'Leave it out of the plan',
    ]);
    expect(texts({ ...view, facts: {} })).toEqual(['Enter when it ends']);
  });
});

it('keeps optional linking without an acknowledgement on unrelated prints', () => {
  expect(
    texts(panel('print_outside', { attempt_id: 'unrelated', facts: { unrelated: true } })),
  ).toEqual(['Link to a plate']);
  expect(
    texts(panel('print_outside_linked', { attempt_id: 'other', facts: { unrelated: true } })),
  ).toEqual(['Open the print']);
});
