import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { VersionsPage } from './versions-page';

const totals = {
  plates_planned: 1,
  plates_total: 1,
  reserved_g: '47',
  last_print_ends_at: '2026-01-15T21:00:00Z',
};

const summary = {
  plan_id: 'v2',
  number: 2,
  title: 'Calculated again',
  state: 'accepted',
  made_at: '2026-01-15T17:16:00Z',
  accepted_at: '2026-12-28T10:00:00Z',
  closed_at: null,
  totals,
  is_demo: false,
};

const move = {
  plate: { run_id: 'r1', number: '1', name: 'Own Cube' },
  place_before: 1,
  place_now: 2,
  starts_before_at: '2026-12-28T09:39:00Z',
  starts_now_at: '2026-01-15T18:20:00Z',
  spools_before: [],
  spools_now: [],
};

describe('VersionsPage', () => {
  async function open(facts: Record<string, unknown>): Promise<string> {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });

    const http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(VersionsPage);
    const settle = async () => {
      fixture.detectChanges();
      await new Promise((resolve) => setTimeout(resolve));
      fixture.detectChanges();
    };

    await settle();
    http
      .expectOne((request) => request.url === '/api/v1/planner/versions')
      .flush({ items: [summary], total: 1, limit: 24, offset: 0 });
    await settle();
    http.expectOne('/api/v1/planner/versions/v2').flush({
      summary,
      causes: [{ code: 'calculated_again', facts }],
      is_first: false,
      before: { ...totals, last_print_ends_at: '2026-12-28T13:09:00Z' },
      moves: [move],
      rows: [],
      days: [],
      kept_risk_at: null,
      propose_again: null,
    });
    await settle();

    return (fixture.nativeElement as HTMLElement).textContent ?? '';
  }

  it('never subtracts the times of two clocks, and says why', async () => {
    const text = await open({ compares_two_clocks: true });

    expect(text).toContain('Own Cube');
    expect(text).toContain('so the times aren’t compared');
    expect(text).not.toMatch(/\d (h|min).* (earlier|later)/);
  });

  it('says how much a plate moved on one clock', async () => {
    expect(await open({})).toMatch(/\d h.* earlier/);
  });
});
