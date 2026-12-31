import { inputBinding, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import type { components } from '../../../core/api/generated/api';
import { DemoState } from '../../../core/demo/demo-state';
import { Clock } from '../../../core/format/clock';
import { PRINTER_STATUS_SOURCE } from '../../../core/shell/shell-sources';
import { weighing } from '../text/test-amounts';
import { SpoolReservations } from './spool-reservations';
import { hold, spoolData } from './test-spool';

const REAL_NOW = Date.parse('2026-12-24T12:00:00Z');

const RECORDING_NOW = Date.parse('2026-01-15T17:16:00Z');

type PlannedPrint = components['schemas']['PlannedPrintOut'];

interface Setup {
  /** How far the clock of the printer source is from the real one. */
  clockOffsetMs: number;

  usesFullDates: boolean;

  isDemoSpool: boolean;

  isDemoPlan: boolean;

  /** When the spool was last weighed; null: never. */
  weighedAt: string | null;
}

const RECORDED_DEMO: Setup = {
  clockOffsetMs: RECORDING_NOW - REAL_NOW,
  usesFullDates: false,
  isDemoSpool: true,
  isDemoPlan: true,
  weighedAt: '2026-01-13T17:16:00Z',
};

async function startsShown(changes: Partial<Setup>): Promise<string> {
  const setup = { ...RECORDED_DEMO, ...changes };
  const planned: PlannedPrint = {
    planned_run_id: 'run-1',
    plate_id: 'plate-1',
    number: '01',
    name: 'Clip and sleeve tests',
    part_names: [],
    project_id: null,
    project_name: null,
    place: 1,
    copy_number: 1,
    try_number: 1,
    starts_at: '2026-01-15T18:16:00Z',
    latest_start_at: null,
    has_started: false,
    is_next: true,
    is_tentative: false,
    is_demo: setup.isDemoPlan,
    lines: [],
  };
  const { page } = spoolData({
    holds: [hold({ held_as: 'reservation', planned })],
    last_weighing: setup.weighedAt ? weighing({ measured_at: setup.weighedAt }) : null,
  });
  page.spool.is_demo = setup.isDemoSpool;

  TestBed.configureTestingModule({
    providers: [
      provideRouter([]),
      { provide: Clock, useValue: { now: signal(REAL_NOW) } },
      {
        provide: PRINTER_STATUS_SOURCE,
        useValue: { snapshot: signal({ clockOffsetMs: setup.clockOffsetMs }) },
      },
      { provide: DemoState, useValue: { usesFullDates: signal(setup.usesFullDates) } },
    ],
  });

  const fixture = TestBed.createComponent(SpoolReservations, {
    bindings: [inputBinding('page', () => page)],
  });
  await fixture.whenStable();

  const element = fixture.nativeElement as HTMLElement;
  const planLink = [...element.querySelectorAll('a')].find(
    (link) => link.textContent.trim() === 'Open plan',
  );

  expect(planLink?.getAttribute('href')).toBe('/planner');

  const text = (fixture.nativeElement as HTMLElement).textContent!.replace(/\s+/g, ' ');

  // Desktop shows a table and a phone a list; both hold the start right after the grams or name.
  return /(Today|Thu|Fri)[^A-Z]*?(Jan 2026, )?\d\d:\d\d(, tentative)?/.exec(text)?.[0] ?? text;
}

describe('the planned starts on the page of a spool', () => {
  it('go by the clock of the recording for your own spool too', async () => {
    expect(await startsShown({ isDemoSpool: false, weighedAt: null })).toBe('Today, 19:16');
  });

  it('keep that clock after you weighed a sample spool', async () => {
    expect(await startsShown({ weighedAt: '2026-12-24T11:00:00Z' })).toBe('Today, 19:16');
  });

  it('have the full date for the sample plan with another source', async () => {
    const shown = await startsShown({ clockOffsetMs: 0, usesFullDates: true });

    expect(shown).toBe('Thu 15 Jan 2026, 19:16');
  });
});
