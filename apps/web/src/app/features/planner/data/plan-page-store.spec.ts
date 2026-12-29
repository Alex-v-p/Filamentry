import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { PlanPageStore } from './plan-page-store';

describe('PlanPageStore', () => {
  it('reads current hours with live status when the accepted plan is unchanged', async () => {
    vi.useFakeTimers();

    try {
      TestBed.configureTestingModule({
        providers: [provideHttpClient(), provideHttpClientTesting(), PlanPageStore],
      });

      const store = TestBed.inject(PlanPageStore);
      const http = TestBed.inject(HttpTestingController);
      const answerPlan = () => {
        http.expectOne('/api/v1/planner/page').flush({ state: 'plan', plan: { plan_id: 'p1' } });
        http
          .expectOne((request) => request.url === '/api/v1/planner/plates')
          .flush({ items: [], total: 0 });
      };

      TestBed.tick();
      answerPlan();
      http.expectOne('/api/v1/planner/settings').flush({
        version: 1,
        weekday_hours: [{ start: '18:00', end: '22:00' }],
      });

      expect(store.plan.data()?.hours?.version).toBe(1);

      const newHours = [{ start: '19:00', end: '21:00' }];
      for (let round = 1; round <= 6; round++) {
        await vi.advanceTimersByTimeAsync(5000);
        answerPlan();
        http.expectOne('/api/v1/planner/settings').flush({ version: 2, weekday_hours: newHours });
        expect(store.plan.data()?.hours?.version).toBe(2);
        expect(store.plan.data()?.hours?.weekday_hours).toEqual(newHours);
      }

      http.verify();
    } finally {
      TestBed.resetTestingModule();
      vi.useRealTimers();
    }
  });
});
