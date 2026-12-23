import { HttpEventType, provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { MeshLoad } from './mesh-load';
import { MeshVersion, PreviewMeshSource } from './preview-mesh-source';
import { InvalidMeshError } from './viewer-types';

const URL = '/api/v1/library/files/f1/preview';

describe('MeshLoad', () => {
  beforeEach(() => vi.useFakeTimers({ now: Date.parse('2026-01-15T12:00:00Z') }));

  afterEach(() => vi.useRealTimers());

  async function start(version: MeshVersion = 'light', show = vi.fn(async () => true)) {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });

    const load = new MeshLoad(TestBed.inject(PreviewMeshSource), async () => true, show);
    const http = TestBed.inject(HttpTestingController);

    load.start({ fileId: 'f1', version });
    await settle();

    const refuse = async (code: string, context = {}, headers = {}) => {
      const text = new TextEncoder().encode(JSON.stringify({ code, detail: code, context }));

      // Copied, because the encoder of the test environment makes a buffer of another realm.
      const body = new Uint8Array(text);

      http
        .expectOne((request) => request.url === URL)
        .flush(body.buffer, { status: 404, statusText: 'x', headers });
      await settle();
    };

    return { load, http, show, refuse };
  }

  const settle = () => vi.advanceTimersByTimeAsync(0);

  it('says how much has arrived, and hands the mesh over', async () => {
    const { load, http, show } = await start();
    const request = http.expectOne(URL);

    request.event({ type: HttpEventType.DownloadProgress, loaded: 14_000, total: 39_000 });
    expect(load.state()).toEqual({ kind: 'loading', loaded: 14_000, total: 39_000 });

    request.flush(new ArrayBuffer(8));
    await settle();

    expect(show).toHaveBeenCalledOnce();
    expect(load.state()).toEqual({ kind: 'shown' });
  });

  it('asks for the full version only when that is wanted', async () => {
    const { http } = await start('full');

    http.expectOne(`${URL}?version=full`);
  });

  it('cancels the request on Stop and when the view goes away', async () => {
    const { load, http } = await start();
    const first = http.expectOne(URL);

    load.stop();
    expect(first.cancelled).toBe(true);
    expect(load.state()).toEqual({ kind: 'stopped' });

    load.start({ fileId: 'f1', version: 'light' });
    await settle();

    const second = http.expectOne(URL);

    load.reset();
    expect(second.cancelled).toBe(true);
  });

  it('does not let a mesh that was stopped while it was read come back', async () => {
    let finish: (shown: boolean) => void = () => undefined;
    const show = vi.fn(() => new Promise<boolean>((resolve) => (finish = resolve)));
    const { load, http } = await start('light', show);

    http.expectOne(URL).flush(new ArrayBuffer(8));
    load.stop();
    finish(true);
    await settle();

    expect(load.state()).toEqual({ kind: 'stopped' });
  });

  it('asks again by itself while the preview is being made', async () => {
    const { load, http, refuse } = await start();

    await refuse('preview_not_ready');
    expect(load.state()).toEqual({ kind: 'making' });

    await vi.advanceTimersByTimeAsync(10_000);
    http.expectOne(URL).flush(new ArrayBuffer(8));
    await settle();

    expect(load.state()).toEqual({ kind: 'shown' });
  });

  it('stops waiting after 10 minutes, counted from what the server says', async () => {
    const { load, http, refuse } = await start();

    await refuse(
      'preview_not_ready',
      { since: '2026-01-15T11:49:00Z' },
      { Date: 'Thu, 15 Jan 2026 12:00:00 GMT' },
    );
    expect(load.state()).toEqual({ kind: 'overdue' });

    await vi.advanceTimersByTimeAsync(60_000);
    http.expectNone(URL);
  });

  it('goes on waiting when the clock of this device is far ahead', async () => {
    const { load, refuse } = await start();

    await refuse(
      'preview_not_ready',
      { since: '2026-01-15T10:59:30Z' },
      { Date: 'Thu, 15 Jan 2026 11:00:00 GMT' },
    );
    expect(load.state()).toEqual({ kind: 'making' });
  });

  it('counts from the first answer when the server gives no time of its own', async () => {
    const { load, refuse } = await start();
    const answer = () => refuse('preview_not_ready', { since: '2026-01-15T11:00:00Z' });

    await answer();

    for (let waited = 10; waited < 600; waited += 10) {
      await vi.advanceTimersByTimeAsync(10_000);
      await answer();
      expect(load.state()).toEqual({ kind: 'making' });
    }

    await vi.advanceTimersByTimeAsync(10_000);
    await answer();
    expect(load.state()).toEqual({ kind: 'overdue' });
  });

  it('says nothing of the file when only the full version has trouble', async () => {
    const refused = await start('full');

    await refused.refuse('preview_failed');
    expect(refused.load.state()).toEqual({ kind: 'full_failed' });
  });

  it('shows the light version meanwhile, and the full one as soon as it is made', async () => {
    const { load, http, show, refuse } = await start('full');
    const whole = new ArrayBuffer(16);

    await refuse('preview_not_ready');
    http.expectOne(URL).flush(new ArrayBuffer(8));
    await settle();
    expect(load.state()).toEqual({ kind: 'shown_light' });

    // Neither a lost connection nor the download takes the model away.
    await vi.advanceTimersByTimeAsync(10_000);
    http.expectOne(`${URL}?version=full`).error(new ProgressEvent('error'));
    expect(load.state()).toEqual({ kind: 'shown_light' });

    await vi.advanceTimersByTimeAsync(10_000);

    const request = http.expectOne(`${URL}?version=full`);

    request.event({ type: HttpEventType.DownloadProgress, loaded: 8, total: 16 });
    expect(load.state()).toEqual({ kind: 'shown_light' });

    request.flush(whole);
    await settle();
    expect(show).toHaveBeenLastCalledWith(whole, 'full');
    expect(load.state()).toEqual({ kind: 'shown' });
  });

  it('waits for the full version when the light one is not there either', async () => {
    const { load, http, refuse } = await start('full');

    await refuse('preview_not_ready');
    await refuse('preview_not_ready');
    expect(load.state()).toEqual({ kind: 'making' });

    await vi.advanceTimersByTimeAsync(10_000);
    http.expectOne(`${URL}?version=full`);
  });

  it('cancels the light version that was fetched meanwhile', async () => {
    const { load, http, refuse } = await start('full');

    await refuse('preview_not_ready');

    const light = http.expectOne(URL);

    load.reset();
    expect(light.cancelled).toBe(true);
  });

  it('does not call a file damaged when the memory ran out', async () => {
    const show = vi.fn(() => Promise.reject(new RangeError('Array buffer allocation failed')));
    const { load, http } = await start('light', show);

    http.expectOne(URL).flush(new ArrayBuffer(8));
    await settle();

    expect(load.state()).toEqual({ kind: 'failed', isConnection: false });
  });

  it('tells a damaged shape from a lost connection', async () => {
    const damaged = await start();

    await damaged.refuse('preview_failed');
    expect(damaged.load.state()).toEqual({ kind: 'unreadable' });

    damaged.load.start({ fileId: 'f1', version: 'light' });
    await settle();
    damaged.http.expectOne(URL).error(new ProgressEvent('error'));
    expect(damaged.load.state()).toEqual({ kind: 'failed', isConnection: true });
  });

  it('says that a file that is no mesh cannot be read', async () => {
    const show = vi.fn(() => Promise.reject(new InvalidMeshError('x')));
    const { load, http } = await start('light', show);

    http.expectOne(URL).flush(new ArrayBuffer(8));
    await settle();

    expect(load.state()).toEqual({ kind: 'unreadable' });
  });
});
