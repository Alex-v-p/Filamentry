import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { afterEach, describe, expect, it } from 'vitest';

import { Surfaces } from '../../../shared/ui/surface';
import {
  cleanUpPage,
  find,
  settle,
  setUpSurfaces,
} from '../../../shared/ui/surface/surface-testing';
import { openEstimate } from './estimate-dialog';
import type { PlateFiguresData } from './plate-data';
import { PlateFigureList, PlateFigures } from './plate-figures';

const TOTAL = {
  kind: 'known',
  grams: '12.00',
  duration_s: 3600,
  per_colour: [],
  plates_without_grams: 0,
  plates_without_time: 0,
};

describe('saving a manual estimate without an answer', () => {
  afterEach(cleanUpPage);

  it('locks the values and resolves the original save by its key', async () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    const { opener } = await setUpSurfaces();
    const http = TestBed.inject(HttpTestingController);
    const saved = vi.fn();

    openEstimate(
      TestBed.inject(Surfaces),
      { plate: { key: 'p1', title: 'Cover', colours: [] }, typed: [], saved },
      opener,
    );
    await settle();

    const field = document.querySelector<HTMLInputElement>('input[aria-label^="Grams of"]')!;
    const save = [...document.querySelectorAll('button')].find(
      (button) => button.textContent?.trim() === 'Save figures',
    )!;
    const url = '/api/v1/imports/plates/p1/estimates';

    save.click();
    await settle();
    http.expectNone(url);
    expect(document.activeElement).toBe(field);
    expect(document.body.textContent).toContain('Enter the grams of a colour or the print time.');

    field.value = '12.50';
    field.dispatchEvent(new Event('input'));
    save.click();
    const sent = http.expectOne(url);
    const key = sent.request.headers.get('Idempotency-Key');

    expect(sent.request.body.channels[0].grams).toBe('12.50');
    sent.error(new ProgressEvent('error'));
    await settle();

    expect(field.matches(':disabled')).toBe(true);
    expect(field.value).toBe('12.50');
    save.click();
    http.expectNone(url);
    http.expectOne(`/api/v1/system/saves/${key}/outcome`).flush({ state: 'done' });
    await settle();

    expect(saved).toHaveBeenCalledOnce();
    expect(document.body.textContent).toContain('Figures saved');
  });
});

async function totalOf(changes: object): Promise<string> {
  TestBed.configureTestingModule({
    providers: [provideHttpClient(), provideHttpClientTesting()],
  });
  await setUpSurfaces();

  const http = TestBed.inject(HttpTestingController);
  const fixture = TestBed.createComponent(PlateFigures);

  fixture.componentRef.setInput('modelId', 'm1');
  fixture.componentRef.setInput('revisionId', 'r1');
  await settle();
  http
    .expectOne('/api/v1/imports/revisions/r1/plates')
    .flush({ plates: [{}, {}, {}], total: { ...TOTAL, ...changes } });
  http.expectOne('/api/v1/catalogue/models/m1/files').flush({ files: [] });
  await settle();

  return fixture.nativeElement.textContent.trim();
}

describe('what the plates of a revision need together', () => {
  afterEach(cleanUpPage);

  it('gives the amounts when all are known', async () => {
    expect(await totalOf({})).toContain('3 plates, 12.00 g, 1 h');
  });

  it('never shows a part of the plates as all of them', async () => {
    const words = await totalOf({
      kind: 'at_least',
      plates_without_grams: 2,
      plates_without_time: 1,
    });

    expect(words).toContain('at least 12.00 g (2 plates without grams)');
    expect(words).toContain('(1 plate without time)');
  });

  it('lists the colours without a sum', async () => {
    const words = await totalOf({
      kind: 'per_colour',
      grams: null,
      per_colour: [
        { colour_name: 'Black', colour_hex: null, material: 'PLA', grams: '10.00' },
        { colour_name: 'White', colour_hex: null, material: 'PLA', grams: null },
      ],
    });

    expect(words).toContain('Black PLA: 10.00 g, White PLA: Unknown, without colour-change waste');
  });

  it('says that nothing is known', async () => {
    const words = await totalOf({ kind: 'unknown', grams: null, duration_s: null });

    expect(words).toContain('Grams unknown, Time unknown');
  });
});

describe('changing figures that the owner typed', () => {
  afterEach(cleanUpPage);

  it('starts from what is there, with the colours that are not used', async () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    await setUpSurfaces();

    const fixture = TestBed.createComponent(PlateFigureList);
    const colour = (channel: number, grams: string | null) => ({
      channel,
      grams,
      material: 'PLA',
      colour_name: channel === 1 ? 'Black' : 'White',
      colour_hex: null,
    });

    fixture.componentRef.setInput('modelId', 'm1');
    fixture.componentRef.setInput('revisionId', 'r1');
    fixture.componentRef.setInput('files', []);
    fixture.componentRef.setInput('plate', {
      plate_id: 'p1',
      name: 'Plate 1',
      number: '1',
      beside: [],
      project_questions: [],
      slice_first: null,
      figures: {
        summary: { estimate_id: 'e1', origin: 'typed', state: 'current', for_filaments: null },
        channels: [colour(1, '15.00'), colour(2, null)],
        not_used: [2],
        total_grams: '15.00',
        duration_s: 4800,
        verdict: {
          state: 'current',
          differences: [],
          not_checked: [],
          not_compared: [],
          missing_in_both: [],
        },
      },
    });
    await settle();

    const change = [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')].find(
      (button) => button.textContent?.trim() === 'Change estimate',
    )!;

    change.click();
    await settle();

    const values = [...find('app-estimate-form').querySelectorAll('input')].map(
      (input) => input.value,
    );

    expect(values).toContain('15');
    expect(values).toContain('20');
    expect(find('.cdk-overlay-pane').textContent).toContain('Change estimate');
  });
});

describe('the plan beside the figures of a plate', () => {
  afterEach(cleanUpPage);

  const PLAN = '/api/v1/imports/plates/p1';

  const figuresOf = (grams: string) =>
    ({
      summary: {
        estimate_id: 'e1',
        origin: 'typed',
        state: 'current',
        for_filaments: null,
        model_file_id: null,
        place: 'in_use',
        waits_for_revision_id: null,
      },
      asks_shape: false,
      channels: [{ channel: 1, grams, material: 'PLA', colour_name: 'Black', colour_hex: null }],
      colour_change_waste: null,
      conflicts: [],
      grams_include_waste: null,
      is_confirmed: false,
      more_file_ids: [],
      not_used: [],
      outcome_key: 'plate-basis',
      shape_not_checked: false,
      state_of_grams: 'current',
      total_grams: grams,
      duration_s: 4800,
      verdict: {
        by_date: null,
        has_project: false,
        reason: null,
        shape_reading: 'read',
        state: 'current',
        differences: [],
        not_checked: [],
        not_compared: [],
        missing_in_both: [],
      },
    }) satisfies NonNullable<PlateFiguresData['figures']>;

  const plateOf = (grams: string) =>
    ({
      plate_id: 'p1',
      name: 'Plate 05',
      number: '05',
      beside: [],
      contents: [],
      contents_known: false,
      project: null,
      project_questions: [],
      slice_first: null,
      unassigned_objects: [],
      figures: figuresOf(grams),
    }) satisfies PlateFiguresData;

  const stillEnough = {
    plan: {
      plate: { name: 'Plate 05', number: '05' },
      can_be_planned: true,
      still_fits: true,
      waste_missing: false,
      lines: [
        {
          planned_run_id: 'r1',
          channel: 1,
          spool_id: 's1',
          spool_label: 'Black A',
          spool_code: null,
          reserved_g: '147',
          needed_g: '147',
          more_g: '0',
          room_g: '10',
        },
      ],
    },
  };

  async function compactPlate(
    plate: PlateFiguresData,
    plan: typeof stillEnough.plan | null = null,
  ): Promise<HTMLElement> {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });
    await setUpSurfaces();

    const fixture = TestBed.createComponent(PlateFigureList);

    fixture.componentRef.setInput('modelId', 'm1');
    fixture.componentRef.setInput('revisionId', 'r1');
    fixture.componentRef.setInput('files', []);
    fixture.componentRef.setInput('compact', true);
    fixture.componentRef.setInput('plate', plate);
    await settle();
    TestBed.inject(HttpTestingController).expectOne(PLAN).flush({ plan });
    await settle();

    return fixture.nativeElement;
  }

  it('keeps figures and an attention reason visible while Details is closed', async () => {
    const plate = plateOf('15.00');
    const page = await compactPlate({
      ...plate,
      figures: {
        ...plate.figures,
        duration_s: null,
        state_of_grams: 'old',
        summary: { ...plate.figures.summary, state: 'old' },
        verdict: { ...plate.figures.verdict, state: 'old', reason: 'another_shape_was_sliced' },
      },
    });
    const details = page.querySelector('details')!;

    expect(details.open).toBe(false);
    expect(page.querySelector(':scope > .row')?.textContent).toContain('15.00 g');
    expect(page.querySelector(':scope > .row .s.m')?.textContent).toContain('Time unknown');
    expect(page.querySelector(':scope > .text-warn')?.textContent).toContain(
      'Another shape was sliced.',
    );
    expect(details.querySelector('summary')?.textContent?.trim()).toBe('Details');
    expect(details.textContent).toContain('Entered by you');
    expect(details.textContent).toContain('Attach sliced file');

    const addTime = [...page.querySelectorAll('button')].find(
      (button) => button.textContent?.trim() === 'Add print time',
    )!;
    addTime.click();
    await settle();

    expect(find('[data-surface-title]').textContent).toContain('Add print time');
  });

  it.each([
    ['old', 'The grams are from an older slice.'],
    ['not_confirmed', 'The grams are from a slice that hasn’t been confirmed.'],
  ] as const)(
    'leaves grams empty and explains why when the grams verdict is %s',
    async (state, note) => {
      const plate = plateOf('12.345');
      const page = await compactPlate({
        ...plate,
        figures: {
          ...plate.figures,
          summary: { ...plate.figures.summary, origin: 'sliced_3mf', state: 'incomplete' },
          verdict: { ...plate.figures.verdict, state: 'incomplete' },
          state_of_grams: state,
          duration_s: null,
        },
      });

      [...page.querySelectorAll('button')]
        .find((button) => button.textContent?.trim() === 'Add print time')!
        .click();
      await settle();

      expect(document.body.textContent).toContain(note);
      expect((find('input[aria-label^="Grams of"]') as HTMLInputElement).value).toBe('');
    },
  );

  it('keeps the exact slicer grams, explicit total and waste flag when only a time is entered', async () => {
    const plate = plateOf('12.345');
    const black = plate.figures.channels[0];
    const page = await compactPlate({
      ...plate,
      figures: {
        ...plate.figures,
        summary: { ...plate.figures.summary, origin: 'sliced_3mf', state: 'incomplete' },
        verdict: { ...plate.figures.verdict, state: 'incomplete' },
        duration_s: null,
        total_grams: '15.846',
        channels: [
          black,
          { ...black, channel: 2, colour_name: 'White', grams: '3.50' },
          { ...black, channel: 3, colour_name: 'Red', grams: null },
        ],
        not_used: [3],
        grams_include_waste: true,
      },
    });

    [...page.querySelectorAll('button')]
      .find((button) => button.textContent?.trim() === 'Add print time')!
      .click();
    await settle();

    const time = find('app-duration-field input[aria-label="Hours"]') as HTMLInputElement;
    time.value = '1';
    time.dispatchEvent(new Event('input'));
    await settle();
    [...document.querySelectorAll('button')]
      .find((button) => button.textContent?.trim() === 'Save figures')!
      .click();

    const save = TestBed.inject(HttpTestingController).expectOne(`${PLAN}/estimates`);
    expect(save.request.body).toMatchObject({
      duration_s: 3600,
      total_grams: '15.846',
      channels: [
        { channel: 1, grams: '12.345' },
        { channel: 2, grams: '3.50' },
        { channel: 3, grams: null },
      ],
      not_used: [3],
      grams_include_waste: true,
    });
    save.flush({});
    await settle();
  });

  it('shows each spool warning on its own line beside the waste warning with Details closed', async () => {
    const plate = plateOf('15.00');
    const line = stillEnough.plan.lines[0];
    const page = await compactPlate(
      { ...plate, figures: { ...plate.figures, colour_change_waste: 'probably_missing' } },
      {
        ...stillEnough.plan,
        still_fits: false,
        waste_missing: true,
        lines: [
          { ...line, needed_g: '149', more_g: '2', room_g: '1' },
          {
            ...line,
            channel: 2,
            spool_id: 's2',
            spool_label: 'White',
            needed_g: '150',
            more_g: '3',
            room_g: '2',
          },
          {
            ...line,
            channel: 3,
            spool_id: 's3',
            spool_label: 'Sage',
            needed_g: '148',
            more_g: '1',
            room_g: '10',
          },
        ],
      },
    );

    expect(page.querySelector('details')?.open).toBe(false);
    const warnings = [...page.querySelectorAll(':scope > p.text-warn')].map((p) => p.textContent);

    expect(warnings).toEqual(
      expect.arrayContaining([
        expect.stringContaining('Filament flushed between colours is probably not included.'),
        expect.stringContaining('Keep extra on the 3 spools.'),
        expect.stringContaining('Black A has no room for 2.00 g more.'),
        expect.stringContaining('White has no room for 3.00 g more.'),
        expect.stringContaining('For Sage.'),
      ]),
    );
    expect(warnings.join(' ')).not.toContain('still has room');
  });

  it('flags an estimate awaiting confirmation beside the estimate in use', async () => {
    const plate = plateOf('15.00');
    const next = figuresOf('16.00');
    const page = await compactPlate({
      ...plate,
      beside: [
        {
          ...next,
          summary: {
            ...next.summary,
            estimate_id: 'e2',
            origin: 'gcode',
            place: 'beside',
            state: 'not_confirmed',
          },
          verdict: { ...next.verdict, state: 'not_confirmed' },
        },
      ],
    });

    const details = page.querySelector('details')!;
    expect(details.open).toBe(false);
    expect(page.querySelector(':scope > .row')?.textContent).toContain('Estimated');
    expect(page.querySelector(':scope > .text-warn')?.textContent).toContain(
      'Confirm the new estimate in Details.',
    );
    expect(details.textContent).toContain('I sliced it as it is now');
  });

  it('shows grams per colour and the shape warning before opening Details', async () => {
    const plate = plateOf('12.50');
    const black = plate.figures.channels[0];
    const page = await compactPlate({
      ...plate,
      figures: {
        ...plate.figures,
        summary: { ...plate.figures.summary, origin: 'gcode' },
        channels: [black, { ...black, channel: 2, colour_name: 'White', grams: '3.50' }],
        total_grams: null,
        is_confirmed: true,
        shape_not_checked: true,
      },
    });

    expect(page.querySelector('details')?.open).toBe(false);
    const summary = page.querySelector(':scope > .row')?.textContent;
    expect(summary).toContain('Black PLA: 12.50 g');
    expect(summary).toContain('White PLA: 3.50 g');
    expect(summary).toContain('Shape not checked');
  });

  it('never leaves the old sentence beside new figures when the plan does not load', async () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });
    await setUpSurfaces();

    const http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(PlateFigureList);
    const text = () => (fixture.nativeElement as HTMLElement).textContent ?? '';

    fixture.componentRef.setInput('modelId', 'm1');
    fixture.componentRef.setInput('revisionId', 'r1');
    fixture.componentRef.setInput('files', []);
    fixture.componentRef.setInput('plate', plateOf('15.00'));
    await settle();
    http.expectOne(PLAN).flush(stillEnough);
    await settle();
    expect(text()).toContain('still enough');

    fixture.componentRef.setInput('plate', plateOf('17.00'));
    await settle();
    http.expectOne(PLAN).flush({}, { status: 500, statusText: 'Server error' });
    await settle();

    expect(text()).not.toContain('still enough');
    expect(text()).toContain('Your plan didn’t load');
  });

  it.each([
    ['confirm', 'I sliced it as it is now', 'Estimate confirmed'],
    ['use', 'Use these figures', 'These figures are in use'],
  ] as const)('recovers the result of %s without sending it again', async (action, words, done) => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });
    await setUpSurfaces();

    const http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(PlateFigureList);
    const changed = vi.fn();
    const plate = plateOf('15.00');
    const figures = {
      ...plate.figures,
      outcome_key: 'plate-basis',
      summary: {
        ...plate.figures.summary,
        state: action === 'confirm' ? 'not_confirmed' : 'current',
      },
    };

    fixture.componentRef.setInput('modelId', 'm1');
    fixture.componentRef.setInput('revisionId', 'r1');
    fixture.componentRef.setInput('files', []);
    fixture.componentRef.setInput('plate', {
      ...plate,
      figures: null,
      beside: [figures],
    });
    fixture.componentInstance.changed.subscribe(changed);
    await settle();

    const button = [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')].find(
      (one) => one.textContent?.trim() === words,
    )!;
    const url = `/api/v1/imports/figures/e1/${action}`;

    button.click();
    const sent = http.expectOne(url);
    const key = sent.request.headers.get('Idempotency-Key');

    sent.error(new ProgressEvent('error'));
    await settle();

    const outcome = http.expectOne(`/api/v1/system/saves/${key}/outcome`);

    expect(changed).not.toHaveBeenCalled();
    button.click();
    http.expectNone(url);
    outcome.flush({ state: 'done', result: null });
    await settle();

    expect(changed).toHaveBeenCalledOnce();
    expect(document.body.textContent).toContain(done);
  });
});
