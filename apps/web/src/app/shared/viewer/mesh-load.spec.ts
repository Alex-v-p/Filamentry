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

    const refuse = async (code: string, context = {}) => {
      const text = new TextEncoder().encode(JSON.stringify({ code, detail: code, context }));

      // Copied, because the encoder of the test environment makes a buffer of another realm.
      const body = new Uint8Array(text);

      http.expectOne(URL).flush(body.buffer, { status: 404, statusText: 'x' });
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

    await refuse('preview_not_ready', { since: '2026-01-15T11:49:00Z' });
    expect(load.state()).toEqual({ kind: 'overdue' });

    await vi.advanceTimersByTimeAsync(60_000);
    http.expectNone(URL);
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
