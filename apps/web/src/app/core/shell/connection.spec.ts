import { HttpClient, provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { Connection } from './connection';
import { connectionInterceptor } from './connection-interceptor';

describe('Connection', () => {
  let connection: Connection;
  let http: HttpTestingController;
  let client: HttpClient;
  let stop: () => void = () => {};

  beforeEach(() => {
    vi.useFakeTimers();
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(withInterceptors([connectionInterceptor])),
        provideHttpClientTesting(),
      ],
    });
    connection = TestBed.inject(Connection);
    http = TestBed.inject(HttpTestingController);
    client = TestBed.inject(HttpClient);
  });

  afterEach(() => {
    stop();
    stop = () => {};
    vi.useRealTimers();
  });

  function answer(status: number, body: object = {}, url = '/api/v1/models') {
    client.get(url).subscribe({ error: () => {} });
    http.expectOne(url).flush(body, { status, statusText: 'test' });
  }

  it('is offline after two missed answers in a row, not after one', () => {
    answer(502);

    expect(connection.isOffline()).toBe(false);

    answer(200);
    answer(502);

    expect(connection.isOffline()).toBe(false);

    answer(502);

    expect(connection.isOffline()).toBe(true);
  });

  it('counts a refusal as an answer', () => {
    answer(502);
    answer(503, { code: 'database_not_ready' });
    answer(502);

    expect(connection.isOffline()).toBe(false);
  });

  it('shows that it is back for 5 s and tells pages to refresh', () => {
    answer(502);
    answer(502);
    answer(200);

    expect(connection.state()).toBe('back');
    expect(connection.restored()).toBe(1);

    vi.advanceTimersByTime(5000);

    expect(connection.state()).toBe('online');
  });

  it('keeps the age of the data while nothing answers', () => {
    vi.setSystemTime(1000);
    answer(200);
    vi.setSystemTime(90_000);
    answer(502);
    answer(502);

    expect(connection.loadedAt()).toBe(1000);
  });

  it('tries every 10 s and counts a try without an answer in time', () => {
    stop = connection.watch();

    vi.advanceTimersByTime(10_000);
    http.expectOne('/api/v1/system/info');
    vi.advanceTimersByTime(8000);

    expect(connection.isOffline()).toBe(false);

    vi.advanceTimersByTime(2000);
    http.expectOne('/api/v1/system/info');
    vi.advanceTimersByTime(8000);

    expect(connection.isOffline()).toBe(true);
  });

  it('is offline at once when the browser loses the network', () => {
    stop = connection.watch();

    window.dispatchEvent(new Event('offline'));

    expect(connection.isOffline()).toBe(true);
  });
});
