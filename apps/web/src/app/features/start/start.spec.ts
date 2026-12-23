import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { Start } from './start';

describe('Start', () => {
  async function renderWith(status: number, body: object) {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    const fixture = TestBed.createComponent(Start);
    fixture.detectChanges();

    TestBed.inject(HttpTestingController)
      .expectOne('/api/v1/system/info')
      .flush(body, { status, statusText: 'test' });
    await fixture.whenStable();

    return fixture.nativeElement.querySelector('[role=status]').textContent;
  }

  it('tells an unreachable server apart from a refused request', async () => {
    expect(await renderWith(401, {})).toContain('running');

    TestBed.resetTestingModule();

    expect(await renderWith(502, {})).toContain('cannot reach');
  });
});
