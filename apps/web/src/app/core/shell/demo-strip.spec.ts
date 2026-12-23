import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { Connection } from './connection';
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

  it('asks again every 30 s, so that the words follow the server', async () => {
    vi.useFakeTimers();
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });

    const fixture = TestBed.createComponent(DemoStrip);
    const http = TestBed.inject(HttpTestingController);

    TestBed.tick();
    http.expectOne('/api/v1/system/info').flush({ demo: true });

    await vi.advanceTimersByTimeAsync(30_000);
    http.expectOne('/api/v1/system/info').flush({ demo: false });
    TestBed.tick();

    expect((fixture.nativeElement as HTMLElement).querySelector('.demo')).toBeNull();
  });

  it('stays when the read after a reconnect fails, and follows the next answer', async () => {
    vi.useFakeTimers();

    const restored = signal(0);

    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: Connection, useValue: { restored } },
      ],
    });

    const fixture = TestBed.createComponent(DemoStrip);
    const http = TestBed.inject(HttpTestingController);
    const strip = () => (fixture.nativeElement as HTMLElement).querySelector('.demo');

    TestBed.tick();
    http.expectOne('/api/v1/system/info').flush({ demo: true });

    restored.set(1);
    TestBed.tick();
    http.expectOne('/api/v1/system/info').flush({}, { status: 503, statusText: 'test' });
    TestBed.tick();
    expect(strip()).not.toBeNull();

    await vi.advanceTimersByTimeAsync(10_000);
    http.expectOne('/api/v1/system/info').flush({ demo: false });
    TestBed.tick();
    expect(strip()).toBeNull();
  });
});
