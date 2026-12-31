import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { AlertsBell } from './alerts-bell';
import { ALERT_COUNT } from './shell-sources';

const SUMMARY = '/api/v1/alerts/summary';

it('keeps the bell quiet while loading and distinguishes a failed count from zero', async () => {
  TestBed.configureTestingModule({
    providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
  });

  const fixture = TestBed.createComponent(AlertsBell);
  const alertCount = TestBed.inject(ALERT_COUNT);
  const http = TestBed.inject(HttpTestingController);
  const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible');

  try {
    fixture.componentRef.setInput('count', null);
    TestBed.runInInjectionContext(() => alertCount.watch());
    fixture.detectChanges();

    const badge = () =>
      (fixture.nativeElement as HTMLElement).querySelector('span[aria-hidden="true"]');
    expect(badge()).toBeNull();

    http.expectOne(SUMMARY).flush(null, { status: 503, statusText: 'Unavailable' });
    await fixture.whenStable();
    fixture.detectChanges();

    expect(badge()?.textContent?.trim()).toBe('?');

    alertCount.refresh?.();
    http.expectOne(SUMMARY).flush({ actionable_count: 0, new_count: 3, failures_while_muted: 0 });
    fixture.componentRef.setInput('count', alertCount.count());
    fixture.detectChanges();

    expect(badge()).toBeNull();
    http.verify();
  } finally {
    visibility.mockRestore();
  }
});
