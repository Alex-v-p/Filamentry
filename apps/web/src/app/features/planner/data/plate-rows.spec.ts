import { rowStatusView } from '../text/row-status';
import type { AcceptedRow } from './page-types';
import { planRow } from './plate-rows';

function row(changes: object): AcceptedRow {
  return {
    plate: { run_id: 'r1', number: '01', name: 'Frame' },
    status: 'planned',
    lines: [],
    duration_s: null,
    times: {
      starts_at: null,
      ends_at: null,
      start_is_tentative: false,
      end_is_tentative: false,
    },
    left_out: null,
    short: null,
    is_placeholder: false,
    ...changes,
  } as unknown as AcceptedRow;
}

const line = (changes: object) => ({
  channel: 1,
  colour_name: 'Black',
  spool: { label: 'Black B', code: null },
  slot: 1,
  reserved_g: null,
  needed_g: '314',
  grams_unknown: false,
  ...changes,
});

describe('planRow', () => {
  it('never puts the needed grams in the reserve', () => {
    const found = planRow(row({ status: 'finished', lines: [line({})] }));

    expect(found.reserveG).toBeNull();
    expect(found).toMatchObject({ lines: [{ reservedG: null, neededG: '314' }] });
  });

  it('keeps every colour, and the flags of the grams', () => {
    const found = planRow(
      row({
        is_placeholder: true,
        lines: [
          line({ reserved_g: '27', grams_unknown: true }),
          line({ channel: 2, spool: { label: 'White', code: null }, reserved_g: '5' }),
        ],
      }),
    );

    expect(found).toMatchObject({
      isPlaceholder: true,
      lines: [
        { spoolName: 'Black B', reservedG: '27', gramsUnknown: true },
        { spoolName: 'White', reservedG: '5', gramsUnknown: false },
      ],
    });
  });

  it('says what a left out plate without lines needs', () => {
    const found = planRow(row({ left_out: { needed_g: '35' } }));

    expect(found.reserveG).toBeNull();
    expect(found).toMatchObject({ neededG: '35' });
  });

  it('keeps an unknown shortage unknown', () => {
    const found = planRow(
      row({
        status: 'too_little_filament',
        left_out: { spool: { label: 'White' }, short_g: null, at_least: false },
      }),
    );

    expect(found.status).toMatchObject({ code: 'short', grams: null });
    expect(rowStatusView(found.status).words).toBe('White is short, grams unknown');
  });

  it('carries which times are tentative', () => {
    const times = {
      starts_at: '2026-01-15T17:00:00Z',
      ends_at: '2026-01-15T19:00:00Z',
      start_is_tentative: false,
      end_is_tentative: true,
    };

    expect(planRow(row({ times }))).toMatchObject({
      startIsTentative: false,
      endIsTentative: true,
    });
  });
});
