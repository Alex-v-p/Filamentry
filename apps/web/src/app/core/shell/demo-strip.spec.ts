import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { DemoStrip } from './demo-strip';

describe('DemoStrip', () => {
  afterEach(() => vi.useRealTimers());

  it('asks again after a failed first read', async () => {
    vi.useFakeTimers();
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });

    const fixture = TestBed.createComponent(DemoStrip);
    const http = TestBed.inject(HttpTestingController);

    TestBed.tick();
    http.expectOne('/api/v1/system/info').flush({}, { status: 503, statusText: 'test' });
    TestBed.tick();
    await vi.advanceTimersByTimeAsync(10_000);
    http.expectOne('/api/v1/system/info').flush({ demo: true });
    TestBed.tick();

    expect((fixture.nativeElement as HTMLElement).querySelector('.demo')).not.toBeNull();
  });
});
