import { plateMenu, type PlateDoes } from '../menus/plate-menu';
import { placesOf } from '../sheets/pin-dialog';
import { plateRow, reserveLines, rowAction, rowStatus, type ServerRow } from './plate-row';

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
});
