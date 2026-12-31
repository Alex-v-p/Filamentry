import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import type { PageView } from '../data/page-types';
import { FinishedPlan } from './finished-plan';

describe('FinishedPlan', () => {
  it('doesn’t give a planned time as the time the last print came off', () => {
    TestBed.configureTestingModule({ providers: [provideRouter([])] });

    const fixture = TestBed.createComponent(FinishedPlan);

    fixture.componentRef.setInput('page', {
      now: '2026-02-09T17:00:00Z',
      left_out: 0,
      plan: { closed_at: '2026-01-20T20:00:00Z' },
      totals: { plates_planned: 8, off_bed_at: '2026-01-19T17:00:00Z' },
    } as unknown as PageView);
    fixture.detectChanges();

    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';

    expect(text).not.toContain('came off');
    expect(text).toContain('The plan was finished Tuesday at 21:00, 20 Jan.');
  });
});
