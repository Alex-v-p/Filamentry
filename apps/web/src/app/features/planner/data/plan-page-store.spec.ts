import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { PlanPageStore } from './plan-page-store';

describe('PlanPageStore', () => {
  it('refreshes live status every five seconds and reads hours every thirty seconds', async () => {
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
      http.expectOne('/api/v1/planner/settings').flush({ version: 1 });

      for (let round = 1; round <= 5; round++) {
        await vi.advanceTimersByTimeAsync(5000);
        answerPlan();
        http.expectNone('/api/v1/planner/settings');
        expect(store.plan.data()?.hours?.version).toBe(1);
      }

      await vi.advanceTimersByTimeAsync(5000);
      answerPlan();
      http.expectOne('/api/v1/planner/settings').flush({ version: 2 });
      expect(store.plan.data()?.hours?.version).toBe(2);
      http.verify();
    } finally {
      TestBed.resetTestingModule();
      vi.useRealTimers();
    }
  });
});
