import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { AlertsSection } from './alerts-section';

describe('the alerts in the settings', () => {
  it('lead only to the alert kinds, the one page there is', async () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });

    const http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(AlertsSection);

    await fixture.whenStable();
    http.expectOne('/api/v1/alerts/kinds').flush({ items: [] });
    http.expectOne('/api/v1/ai/controls').flush({ enabled: true, detection_enabled: false });
    await fixture.whenStable();

    const element = fixture.nativeElement as HTMLElement;
    const links = [...element.querySelectorAll('a')].map((link) => link.getAttribute('href'));

    expect(links).toEqual(['/alerts/settings']);
  });
});
