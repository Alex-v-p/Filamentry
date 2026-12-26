import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { FORM_SURFACES } from '../../../shared/ui/forms/pickers/form-surfaces';
import { Surfaces } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { settingsView } from '../testing';
import { PlanningPage } from './planning-page';

async function openPage(view = settingsView()) {
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(),
      provideHttpClientTesting(),
      { provide: FORM_SURFACES, useExisting: Surfaces },
      provideRouter([{ path: 'settings/planning', component: PlanningPage }]),
    ],
  });

  const http = TestBed.inject(HttpTestingController);
  const harness = await RouterTestingHarness.create();

  await harness.navigateByUrl('/settings/planning');
  http.expectOne('/api/v1/planner/settings').flush(view);
  await harness.fixture.whenStable();
  http.expectOne((request) => request.url === '/api/v1/planner/dates').flush({ items: [] });
  await harness.fixture.whenStable();

  const page = () => harness.routeNativeElement!;

  const field = (label: string) => {
    const found = [...page().querySelectorAll('label')].find(
      (element) => element.textContent!.trim() === label,
    );

    return page().querySelector<HTMLInputElement>(`#${found!.getAttribute('for')}`)!;
  };

  const type = async (input: HTMLInputElement, text: string) => {
    input.value = text;
    input.dispatchEvent(new Event('input'));
    input.dispatchEvent(new Event('blur'));
    await harness.fixture.whenStable();
  };

  const submit = async () => {
    page().querySelector('form')!.dispatchEvent(new Event('submit'));
    await harness.fixture.whenStable();
  };

  const bar = () => page().querySelector('[aria-label="Unsaved changes"]');

  return { http, harness, page, field, type, submit, bar };
}

afterEach(() => TestBed.resetTestingModule());

describe('planning settings', () => {
  it('sends the typed values with the loaded version, and the bar goes after saving', async () => {
    const { http, field, type, submit, bar, harness } = await openPage();
    const success = vi.spyOn(TestBed.inject(Toasts), 'success');

    expect(bar()).toBeNull();
    await type(field('Minutes per swap'), '20');
    await submit();

    const sent = http.expectOne('/api/v1/planner/settings');

    expect(sent.request.method).toBe('PUT');
    expect(sent.request.headers.get('Idempotency-Key')).toBeTruthy();
    expect(sent.request.body).toMatchObject({ swap_time_s: 1200, version: 4 });
    sent.flush({ ...settingsView({ swap_time_s: 1200, version: 5 }), event_id: 'event-1' });
    await harness.fixture.whenStable();

    expect(bar()).toBeNull();
    expect(success).toHaveBeenCalled();
  });

  it('saves filament values while the swap hours were never set, and leaves them unset', async () => {
    const view = settingsView({ weekday_hours: null, weekend_hours: null, hours_owner: null });
    const { http, field, type, submit } = await openPage(view);

    await type(field('Spare percentage'), '10');
    await submit();

    expect(http.expectOne('/api/v1/planner/settings').request.body).toMatchObject({
      weekday_hours: null,
      weekend_hours: null,
      extra_percent: '10',
    });
  });

  it('refuses hours that run into the sleep hours', async () => {
    const { http, page, type, submit } = await openPage();
    const end = page().querySelectorAll<HTMLInputElement>('app-hours-field input')[1];

    await type(end, '23:30');
    await submit();

    http.expectNone('/api/v1/planner/settings');
    expect(page().textContent).toContain('You’re asleep from 23:00');
  });

  it('refuses a number outside its range', async () => {
    const { http, field, type, submit } = await openPage();

    await type(field('Minutes later allowed'), '400');
    await submit();

    http.expectNone('/api/v1/planner/settings');
  });

  it('saves a switch at once, without the typed values', async () => {
    const { http, page, field, type, harness } = await openPage();

    await type(field('Minutes per swap'), '20');
    page().querySelector<HTMLButtonElement>('[role=switch]')!.click();
    await harness.fixture.whenStable();

    await vi.waitFor(() => {
      const sent = http.expectOne('/api/v1/planner/settings');

      expect(sent.request.body).toMatchObject({
        prints_may_run_overnight: false,
        swap_time_s: 900,
        version: 4,
      });
    });
  });
});
