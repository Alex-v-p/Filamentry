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

  it('never offers to start a print', () => {
    const outside = panel('print_outside', { attempt_id: 'a' });

    expect(texts(outside)).toEqual(['Leave it out of the plan', 'It’s one of my plates']);
  });
});
