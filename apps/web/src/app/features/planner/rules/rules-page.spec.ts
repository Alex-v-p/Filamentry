import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { FORM_SURFACES } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';

import { settingsView } from '../../settings/testing';
import { RulesPage } from './rules-page';

describe('RulesPage', () => {
  let fixture: ComponentFixture<RulesPage>;
  let http: HttpTestingController;

  beforeEach(async () => {
    vi.useFakeTimers();

    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        { provide: FORM_SURFACES, useExisting: Surfaces },
      ],
    });

    http = TestBed.inject(HttpTestingController);
    fixture = TestBed.createComponent(RulesPage);
    fixture.detectChanges();
    http.expectOne('/api/v1/planner/settings').flush(settingsView());
    await settle();
  });

  afterEach(() => {
    fixture.destroy();
    vi.useRealTimers();
  });

  async function settle(): Promise<void> {
    await vi.advanceTimersByTimeAsync(600);
    fixture.detectChanges();
  }

  const element = () => fixture.nativeElement as HTMLElement;

  const nightSwitch = () =>
    [...element().querySelectorAll<HTMLButtonElement>('[role="switch"]')].find((one) =>
      element()
        .querySelector(`[id="${one.getAttribute('aria-labelledby')}"]`)
        ?.textContent!.includes('Prints may run overnight'),
    )!;

  it('shows the effect of a change before anything is saved', async () => {
    http.expectNone('/api/v1/planner/previews');

    nightSwitch().click();
    await settle();

    const request = http.expectOne('/api/v1/planner/previews');

    expect(request.request.body.change.settings.prints_may_run_overnight).toBe(false);
    http.expectNone((sent) => sent.method === 'PUT');
  });
});
