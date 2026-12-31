import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { PrintResultForms } from '../../../shared/prints/result-form/print-result-forms';
import { FORM_SURFACES } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';
import { cleanUpPage, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, press, setUpOrganise } from '../../library/select/organise-testing';
import { plateRow, type ServerRow } from '../plates/plate-row';
import { PlateMenus } from './plate-menus';

const ROW = {
  plate: {
    run_id: 'run-1',
    plate_id: 'holder',
    project_id: 'box',
    number: '01',
    name: 'Holder',
    part_names: [],
    has_copies: false,
    try_number: 1,
  },
  place: 1,
  status: 'finished',
  lines: [],
  left_out: null,
  times: {},
  attempt_id: null,
} as unknown as ServerRow;

describe('PlateMenus', () => {
  let http: HttpTestingController;

  beforeEach(async () => {
    sessionStorage.clear();
    TestBed.configureTestingModule({
      providers: [{ provide: FORM_SURFACES, useExisting: Surfaces }],
    });
    http = await setUpOrganise();
  });

  afterEach(cleanUpPage);

  it('prints once more than the draft already says, and Undo goes back to that', async () => {
    const origin = document.body.appendChild(document.createElement('button'));

    void TestBed.inject(PlateMenus).open({ row: plateRow(ROW), origin });
    await answer(http, '/api/v1/planner/draft', {
      changes: [
        {
          is_used: true,
          change: { kind: 'print_again', project_id: 'box', plate_id: 'holder', times: 1 },
        },
      ],
    });
    await press('Print this plate again');
    await press('See the new plan');

    const saved = http.expectOne('/api/v1/planner/draft');

    expect(saved.request.body.changes[0].times).toBe(2);
    saved.flush({});
    await settle();
    await press('Undo');

    expect(http.expectOne('/api/v1/planner/draft').request.body.changes[0].times).toBe(1);
  });

  it('opens the log of a print with the name of the plate', async () => {
    const origin = document.body.appendChild(document.createElement('button'));
    const row = plateRow({ ...ROW, status: 'planned' } as ServerRow);
    const open = vi
      .spyOn(TestBed.inject(PrintResultForms), 'open')
      .mockResolvedValue({ kind: 'cancelled' });

    void TestBed.inject(PlateMenus).open({ row, origin });
    await answer(http, '/api/v1/planner/draft', { changes: [] });
    await press('Mark as printed');

    expect(open.mock.calls[0][0]).toEqual({
      use: 'log',
      about: { plannedRunId: 'run-1', plateId: 'holder', name: 'Holder' },
    });
  });

  const BLACK = { channel: 1, material: 'PETG', colour_name: 'Black' };

  const spool = (id: string, colour: string, verdict: string, isPlanned = false) => ({
    spool: { spool_id: id, label: colour, code: null, colour_hex: null },
    material: 'PETG',
    colour_name: colour,
    slot: null,
    is_planned: isPlanned,
    is_chosen: false,
    verdict,
    free_g: '500.000',
    short_g: null,
    in_use_by: null,
  });

  const figureSet = (id: string, filaments: object[] | null) => ({
    summary: { estimate_id: id, origin: 'typed', for_filaments: filaments },
    verdict: { state: 'current' },
    channels: [{ ...BLACK, grams: '27.00' }],
    total_grams: '27.00',
    duration_s: 7200,
  });

  it('chooses a matching spool in two taps, with no comparison or reservation', async () => {
    const origin = document.body.appendChild(document.createElement('button'));
    const row = { ...ROW, status: 'planned' } as ServerRow;
    origin.addEventListener(
      'click',
      () => void TestBed.inject(PlateMenus).chooseSpool([row], origin),
    );
    origin.click();
    await answer(http, '/api/v1/planner/plates/run-1/spools', {
      plates: [ROW.plate],
      groups: [
        {
          ...BLACK,
          choices: [spool('a', 'Black', 'fits', true), spool('b', 'Black', 'fits')],
        },
      ],
      none_holds_all: false,
      without_sample_spools: 0,
    });
    document.querySelectorAll<HTMLInputElement>('input[type=radio]')[1].click();
    await settle();

    const saved = http.expectOne('/api/v1/planner/draft');
    expect(saved.request.body.changes).toEqual([
      { kind: 'spool', run_id: 'run-1', channel: 1, spool_id: 'b' },
    ]);
    saved.flush({});
    await settle();
    http.expectNone('/api/v1/planner/calculations');
    http.expectNone('/api/v1/planner/previews');
    await press('Undo');
    expect(http.expectOne('/api/v1/planner/draft').request.body.changes).toEqual([
      { kind: 'spool', run_id: 'run-1', channel: 1, spool_id: null },
    ]);
  });

  async function chooseWhite(): Promise<void> {
    const origin = document.body.appendChild(document.createElement('button'));
    const row = { ...ROW, status: 'planned' } as ServerRow;

    void TestBed.inject(PlateMenus).chooseSpool([row], origin);
    await answer(http, '/api/v1/planner/plates/run-1/spools', {
      plates: [ROW.plate],
      groups: [
        {
          ...BLACK,
          choices: [spool('b', 'Black', 'fits', true), spool('w', 'White', 'other_colour')],
        },
      ],
      none_holds_all: false,
      without_sample_spools: 0,
    });
    document.querySelectorAll<HTMLInputElement>('input[type=radio]')[1].click();
    await settle();
    await press('Compare plans');
    await answer(http, '/api/v1/imports/plates/holder', { channels: [BLACK] });
  }

  const FIGURES = '/api/v1/imports/plates/holder/figures';

  it('takes another colour with the owner’s OK and new figures, for this print only', async () => {
    await chooseWhite();
    await answer(http, FIGURES, [figureSet('old', null)]);

    expect(document.body.textContent).toContain('counts for this print only');

    await press('Use White PETG');
    await press('Compare plans');

    // The old grams are shown, never used.
    expect(document.body.textContent).toContain('For Black PETG it was ≈27 g, ≈2 h');
    expect(document.body.textContent).toContain('Enter the grams');
    http.expectNone('/api/v1/imports/plates/holder/estimates');

    const [grams, hours] = document.querySelectorAll<HTMLInputElement>('input[type=text]');

    grams.value = '30';
    grams.dispatchEvent(new Event('input'));
    hours.value = '2';
    hours.dispatchEvent(new Event('input'));
    await settle();
    await press('Compare plans');

    const typed = http.expectOne('/api/v1/imports/plates/holder/estimates');

    expect(typed.request.body).toMatchObject({
      channels: [{ channel: 1, material: 'PETG', colour_name: 'White', grams: '30.00' }],
      duration_s: 7200,
      for_filaments: [{ material: 'PETG', colour_name: 'White' }],
    });
    typed.flush({});
    await answer(http, FIGURES, [
      figureSet('old', null),
      figureSet('white', [{ material: 'PETG', colour_name: 'White' }]),
    ]);

    expect(http.expectOne('/api/v1/planner/draft').request.body.changes).toEqual([
      { kind: 'spool', run_id: 'run-1', channel: 1, spool_id: 'w' },
      {
        kind: 'approval',
        run_id: 'run-1',
        channel: 1,
        is_approved: true,
        material: 'PETG',
        colour_name: 'White',
        estimate_id: 'white',
      },
    ]);
  });

  it('goes back to the spools, and stores nothing, when the colour stays', async () => {
    await chooseWhite();
    await answer(http, FIGURES, [figureSet('old', null)]);
    await press('Keep Black PETG');

    http.expectNone('/api/v1/planner/draft');
    http.expectOne('/api/v1/planner/plates/run-1/spools');
  });

  it('enters an estimate for a plate that has none', async () => {
    const origin = document.body.appendChild(document.createElement('button'));
    const row = plateRow({ ...ROW, status: 'no_estimate' } as ServerRow);

    void TestBed.inject(PlateMenus).open({ row, origin, action: 'enter' });
    await answer(http, '/api/v1/imports/plates/holder', { channels: [] });
    await press('Save figures');

    expect(document.body.textContent).toContain('Enter the grams');
    const hours = document.querySelector<HTMLInputElement>('input[inputmode=numeric]')!;
    hours.value = ' h ';
    hours.dispatchEvent(new Event('input'));
    await settle();
    await press('Save figures');

    expect(document.body.textContent).toContain('Enter the grams');
    http.expectNone('/api/v1/imports/plates/holder/estimates');
  });

  it('saves one colour alone in one tap after entry, leaving time and other colours alone', async () => {
    const origin = document.body.appendChild(document.createElement('button'));
    const row = plateRow({ ...ROW, status: 'no_estimate' } as ServerRow);
    void TestBed.inject(PlateMenus).open({ row, origin, action: 'enter' });
    await answer(http, '/api/v1/imports/plates/holder', {
      channels: [BLACK, { ...BLACK, channel: 2 }],
    });

    const grams = document.querySelector<HTMLInputElement>('input[inputmode=decimal]')!;
    grams.value = '12.345';
    grams.dispatchEvent(new Event('input'));
    await settle();
    await press('Save figures');

    const body = http.expectOne('/api/v1/imports/plates/holder/estimates').request.body;
    expect(body.patch).toBe(true);
    expect(body.channels).toEqual([{ channel: BLACK.channel, grams: '12.345' }]);
    expect(body).not.toHaveProperty('duration_s');
  });

  it('confirms figures that nobody checked yet, with what was shown', async () => {
    const origin = document.body.appendChild(document.createElement('button'));
    const row = plateRow({ ...ROW, status: 'not_confirmed' } as ServerRow);

    void TestBed.inject(PlateMenus).open({ row, origin, action: 'check' });
    await answer(http, FIGURES, [
      {
        ...figureSet('open', null),
        verdict: { state: 'not_confirmed' },
        shape_not_checked: true,
        asks_shape: false,
        grams_include_waste: null,
        outcome_key: 'shown',
      },
    ]);
    await press('I sliced it as it is now');

    expect(http.expectOne('/api/v1/imports/figures/open/confirm').request.body).toEqual({
      outcome_key: 'shown',
      also: [],
    });
  });
});
