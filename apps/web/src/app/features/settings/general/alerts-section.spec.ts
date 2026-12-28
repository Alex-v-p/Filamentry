import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { AlertsSection } from './alerts-section';

describe('the alerts in the settings', () => {
  it('shows the followed detector even when the owner’s AI controls are off', async () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });

    const http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(AlertsSection);

    await fixture.whenStable();
    http.expectOne('/api/v1/alerts/kinds').flush({ items: [] });
    http.expectOne('/api/v1/ai/detection/page').flush({
      source: 'demo',
      switches: [{ source: 'demo', is_on: true, blocked_by: null, changed_at: null }],
    });
    await fixture.whenStable();

    const element = fixture.nativeElement as HTMLElement;
    const links = [...element.querySelectorAll('a')].map((link) => link.getAttribute('href'));

    expect(links).toEqual(['/alerts/settings', '/alerts/detection']);
    expect(element.textContent).not.toContain('isn’t part of this version');
    expect(element.textContent).toContain('On for the demo recording');
  });
});
