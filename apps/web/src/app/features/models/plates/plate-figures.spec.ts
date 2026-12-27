import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { afterEach, describe, expect, it } from 'vitest';

import {
  cleanUpPage,
  find,
  settle,
  setUpSurfaces,
} from '../../../shared/ui/surface/surface-testing';
import { PlateFigureList, PlateFigures } from './plate-figures';

const TOTAL = {
  kind: 'known',
  grams: '12.00',
  duration_s: 3600,
  per_colour: [],
  plates_without_grams: 0,
  plates_without_time: 0,
};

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
      (button) => button.textContent?.trim() === 'Change',
    )!;

    change.click();
    await settle();

    const values = [...find('app-estimate-form').querySelectorAll('input')].map(
      (input) => input.value,
    );

    expect(values).toContain('15');
    expect(values).toContain('20');
    expect(find('.cdk-overlay-pane').textContent).toContain('Change');
  });
});

describe('the plan beside the figures of a plate', () => {
  afterEach(cleanUpPage);

  const PLAN = '/api/v1/imports/plates/p1';

  const figuresOf = (grams: string) => ({
    summary: { estimate_id: 'e1', origin: 'typed', state: 'current', for_filaments: null },
    channels: [{ channel: 1, grams, material: 'PLA', colour_name: 'Black', colour_hex: null }],
    not_used: [],
    total_grams: grams,
    duration_s: 4800,
    verdict: {
      state: 'current',
      differences: [],
      not_checked: [],
      not_compared: [],
      missing_in_both: [],
    },
  });

  const plateOf = (grams: string) => ({
    plate_id: 'p1',
    name: 'Plate 05',
    number: '05',
    beside: [],
    project_questions: [],
    slice_first: null,
    figures: figuresOf(grams),
  });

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
});
