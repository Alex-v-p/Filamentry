import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import type { PlannedPrint } from '../../../shared/prints/result-form/planned-words';
import { NextInPlan } from './next-in-plan';

const PLATE: PlannedPrint = {
  copy_number: 1,
  has_started: false,
  is_demo: false,
  is_next: true,
  is_tentative: false,
  latest_start_at: '2027-01-19T19:35:00Z',
  lines: [],
  name: 'Rear sleeve',
  number: '06',
  part_names: [],
  place: 1,
  planned_run_id: 'run-1',
  plate_id: 'plate-1',
  project_id: null,
  project_name: null,
  starts_at: null,
  try_number: 1,
};

function shown(isBedInUse: boolean): string {
  TestBed.configureTestingModule({
    providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
  });

  const fixture = TestBed.createComponent(NextInPlan);

  fixture.componentRef.setInput('print', PLATE);
  fixture.componentRef.setInput('isBedInUse', isBedInUse);
  fixture.componentRef.setInput('nowMs', Date.parse('2027-01-19T12:00:00Z'));
  fixture.detectChanges();

  return (fixture.nativeElement as HTMLElement).textContent!;
}

it('names the latest start only while the bed is free, and an unknown time as unknown', () => {
  const text = shown(false);

  expect(text).toContain('by 20:35');
  expect(text).toContain('Planned start: Unknown');
});

it('gives no time to start by while an ended print is on the bed', () => {
  expect(shown(true)).toContain('when the bed is clear');
});

it('offers one tap each for a physical start, a missed start or a failure', () => {
  const text = shown(false);
  expect(text).toContain('Started');
  expect(text).toContain('Done');
  expect(text).toContain('Failed');
  expect(text).toContain('Copy 1');
});
