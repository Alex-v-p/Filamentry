import { rowStatusView } from '../text/row-status';
import { plateMenu, type PlateDoes } from '../menus/plate-menu';
import { placesOf } from '../sheets/pin-dialog';
import { plateRow, reserveLines, rowAction, rowStatus, type ServerRow } from './plate-row';
import { gramsDown, gramsUp } from './whole-grams';
import { draftWishes, type DraftView } from '../menus/draft-wishes';
import { removeQuestion } from '../menus/change-plan-menu';
import { refusalOf, spoolChanges, spoolChoice } from '../sheets/spool-choice-dialog';

function serverRow(id: string, more: Partial<ServerRow> = {}): ServerRow {
  return {
    plate: {
      run_id: id,
      plate_id: `plate-${id}`,
      project_id: 'box',
      project_name: 'Box',
      number: id,
      name: 'Holder',
      part_names: [],
      copy_number: 1,
      has_copies: false,
      try_number: 1,
      is_demo: false,
    },
    place: 1,
    status: 'planned',
    progress_pct: null,
    good_pieces: null,
    pieces: null,
    lines: [],
    duration_s: null,
    times: {
      starts_at: null,
      ends_at: null,
      off_bed_at: null,
      start_is_tentative: false,
      end_is_tentative: false,
    },
    left_out: null,
    waste_missing: false,
    shape_not_checked: false,
    is_placeholder: false,
    is_pinned: false,
    is_optional: false,
    overnight: 'as_rules',
    waits_for_fit_of: null,
    attempt_id: null,
    is_in_accepted_plan: true,
    has_started: false,
    ...more,
  };
}

const NOTHING = () => undefined;

const DOES: PlateDoes = {
  rowButton: NOTHING,
  pin: NOTHING,
  unpin: NOTHING,
  addFile: NOTHING,
  chooseSpool: NOTHING,
  markStarted: NOTHING,
  markPrinted: NOTHING,
  leaveOut: NOTHING,
  addToPlan: NOTHING,
  printAgain: NOTHING,
  confirm: NOTHING,
};

function menuOf(row: ServerRow, options = {}): string[] {
  return plateMenu(plateRow(row), DOES, options).flatMap((entry) =>
    typeof entry === 'object' && 'text' in entry ? [entry.text] : [],
  );
}

describe('a plate row', () => {
  it('keeps unknown grams and times unknown', () => {
    const row = plateRow(serverRow('1'));

    expect(row.reserveG).toBeNull();
    expect(row.printSeconds).toBeNull();
    expect(reserveLines(row)).toEqual(['Unknown']);
  });

  it('says how short a spool is', () => {
    const status = rowStatus(
      serverRow('1', {
        status: 'too_little_filament',
        short: {
          spool: { spool_id: 's', label: 'Black C', code: 'B-06', colour_hex: null },
          short_g: '1.20',
          at_least: true,
        },
      }),
    );

    expect(status).toEqual({ code: 'short', spool: 'Black C B-06', grams: 2, atLeast: true });
    expect(rowAction(plateRow(serverRow('1', { status: 'too_little_filament' })))).toBe('fix');
  });

  it('has a button for a missing estimate and for one that isn’t confirmed', () => {
    const none = serverRow('1', { status: 'no_estimate' });
    const open = serverRow('1', { status: 'not_confirmed' });

    expect(rowAction(plateRow(none))).toBe('enter');
    expect(rowAction(plateRow(open))).toBe('check');
    expect(menuOf(none)).toContain('Add a sliced file');
    expect(menuOf(none, { onPhone: true })[0]).toBe('Enter');
  });

  it('never puts the needed grams in the reserve, and marks an old estimate', () => {
    const line = (reserved: string | null, more = {}) =>
      ({
        channel: 1,
        reserved_g: reserved,
        needed_g: '314',
        estimate_g: '287.40',
        grams_unknown: false,
        ...more,
      }) as unknown as ServerRow['lines'][number];

    expect(plateRow(serverRow('1', { status: 'finished', lines: [line(null)] })).reserveG).toBe(
      null,
    );
    expect(
      reserveLines(
        plateRow(
          serverRow('1', {
            is_placeholder: true,
            lines: [line('27', { grams_unknown: true }), line('5', { channel: 2 })],
          }),
        ),
      ),
    ).toEqual(['27 g, grams unknown', '5 g, old estimate']);
  });

  it('offers confirmation before repeating a plate that needs a result', () => {
    expect(menuOf(serverRow('1', { status: 'to_confirm' }))).toEqual([
      'Confirm print',
      'Print this plate again',
    ]);
  });

  it('offers no marking on a proposal', () => {
    const offered = menuOf(serverRow('1'), { isProposal: true });

    expect(offered).not.toContain('Mark as started');
    expect(offered).not.toContain('Mark as printed');
    expect(menuOf(serverRow('1'))).toContain('Mark as started');
  });

  it('offers only "Mark as printed" without figures outside the plan', () => {
    const offered = menuOf(serverRow('1', { status: 'no_estimate', is_in_accepted_plan: false }));

    expect(offered).toContain('Mark as printed');
    expect(offered).not.toContain('Mark as started');
  });

  it('doesn’t pin or move the spool of a printing plate', () => {
    const entries = plateMenu(plateRow(serverRow('1', { status: 'printing' })), DOES);

    expect(
      entries.every(
        (entry) => typeof entry === 'object' && 'unavailable' in entry && entry.unavailable,
      ),
    ).toBe(true);
  });

  it('lists only places after the last started plate, and who holds a pinned one', () => {
    const places = placesOf(
      [
        serverRow('1', { place: 1, has_started: true }),
        serverRow('2', { place: 2 }),
        serverRow('3', { place: 3, is_pinned: true }),
      ],
      '2',
    );

    expect(places.map((place) => place.place)).toEqual([2, 3]);
    expect(places[0].taken).toBeNull();
    expect(places[1].taken).not.toBeNull();
  });

  it('cuts free grams down and rounds shortages up', () => {
    const choice = {
      spool: { spool_id: 's', label: 'Black C', code: null, colour_hex: null },
      slot: null,
      is_planned: false,
      verdict: 'too_little',
      free_g: '29.520',
      short_g: '0.480',
    } as unknown as Parameters<typeof spoolChoice>[0];

    expect(spoolChoice(choice).text).toContain('29 g free');
    expect(refusalOf(choice)).toBe('1 g short');
    expect([gramsDown('29.520'), gramsUp('0.480'), gramsUp('30.000')]).toEqual([
      '29 g',
      '1 g',
      '30 g',
    ]);
  });

  it('never says an unknown shortage is 0', () => {
    const left_out = {
      spool: { spool_id: 's', label: 'White', code: null, colour_hex: null },
      short_g: null,
      at_least: false,
    } as unknown as ServerRow['left_out'];
    const row = plateRow(serverRow('1', { status: 'too_little_filament', left_out }));

    expect(rowStatusView(row.status).words).toBe('Too little filament on White');
  });

  it('says "None" once nothing is reserved, and "Unknown" only without grams', () => {
    const line = (estimate: string | null) =>
      ({
        channel: 1,
        reserved_g: null,
        needed_g: null,
        estimate_g: estimate,
      }) as unknown as ServerRow['lines'][number];

    for (const status of ['failed', 'cancelled', 'partly_good', 'planned'] as const) {
      expect(reserveLines(plateRow(serverRow('1', { status, lines: [line('12.00')] })))).toEqual([
        'None',
      ]);
    }

    expect(reserveLines(plateRow(serverRow('1', { lines: [line(null)] })))).toEqual(['Unknown']);
  });

  it('follows the draft in the menu', () => {
    const wishes = draftWishes({
      changes: [
        { is_used: true, change: { kind: 'pin', run_id: '1', place: null } },
        { is_used: true, change: { kind: 'left_out', run_id: '2', is_left_out: true } },
      ],
    } as unknown as DraftView);

    expect(menuOf(serverRow('1', { is_pinned: true }), { wishes })).toContain('Pin to a place');
    expect(menuOf(serverRow('2'), { wishes })).toContain('Add to the plan');
  });

  it('takes the places from the draft too', () => {
    const wishes = draftWishes({
      changes: [{ is_used: true, change: { kind: 'pin', run_id: '1', place: 2 } }],
    } as unknown as DraftView);
    const rows = [serverRow('1', { place: 1 }), serverRow('2', { place: 2 })];

    expect(placesOf(rows, '2', wishes)[1].taken).not.toBeNull();
  });

  it('chooses a spool on each plate’s own colour number', () => {
    const changes = spoolChanges(
      {
        runIds: ['3', '5'],
        channels: new Map([
          ['3', 1],
          ['5', 2],
        ]),
      },
      [{ channel: 1, spoolId: 's', before: null }],
    );

    expect(changes.map((change) => change.kind === 'spool' && change.channel)).toEqual([1, 2]);
  });

  it('asks for the OK of another colour for one plate only', () => {
    const white = {
      spool: { spool_id: 'w', label: 'White', code: null, colour_hex: null },
      slot: null,
      is_planned: false,
      verdict: 'other_colour',
      free_g: '500.000',
      short_g: null,
    } as unknown as Parameters<typeof spoolChoice>[0];

    expect(spoolChoice(white, true).unavailable).toBeUndefined();
    expect(spoolChoice(white, true).text).toContain('needs your OK');
    expect(spoolChoice(white).unavailable).toContain('Choose one plate at a time');
  });

  it('names the spools that stay in use when the plan is removed', () => {
    const spool = (label: string) => ({ spool_id: label, label, code: null, colour_hex: null });
    const sentences = removeQuestion({
      plan_id: 'p',
      freed_g: '0.000',
      freed: [],
      kept_g: '0.000',
      kept: [],
      kept_for: [],
      still_in_use: [spool('Black A'), spool('White')],
    });

    expect(sentences[0]).toBe('Black A and White stay in use.');
    expect(sentences.join(' ')).not.toContain('free');
  });
});
