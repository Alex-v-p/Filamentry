import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { SessionCache } from '../../../core/data/session-cache';
import { Connection } from '../../../core/shell/connection';
import { DeviceCopy, MOST_MODELS_KEPT } from './device-copy';
import { DEVICE_STORAGE } from './device-storage';
import { memoryStorage, model } from './library-testing';

describe('DeviceCopy', () => {
  function setup() {
    const memory = memoryStorage();

    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: DEVICE_STORAGE, useValue: memory.storage },
      ],
    });

    return { copy: TestBed.inject(DeviceCopy), memory };
  }

  it('keeps at most 500 models, the ones loaded last first', async () => {
    const { copy, memory } = setup();
    const many = (from: number, count: number) =>
      Array.from({ length: count }, (_, index) => model({ id: `${from + index}` }));

    await copy.remember(many(0, MOST_MODELS_KEPT), null, {});
    await copy.remember(many(1000, 2), null, {});

    expect(memory.stored()?.models.length).toBe(MOST_MODELS_KEPT);
    expect(memory.stored()?.models[0].id).toBe('1000');
  });

  it('keeps the list while unseen thumbnails are queued, and keeps those pictures offline', async () => {
    const { copy, memory } = setup();
    const models = ['first', 'below-the-fold'].map((id) =>
      model({ id, preview_state: 'ready', preview_file_id: id }),
    );
    const pictures = new Map<string, Blob>();
    vi.spyOn(memory.storage, 'writePreview').mockImplementation(async (id, blob) => {
      pictures.set(id, blob);
    });
    vi.spyOn(memory.storage, 'readPreview').mockImplementation(
      async (id) => pictures.get(id) ?? null,
    );
    let answerFirst = (_response: Response) => {};
    const first = new Promise<Response>((resolve) => {
      answerFirst = resolve;
    });
    const fetch = vi
      .spyOn(globalThis, 'fetch')
      .mockReturnValueOnce(first)
      .mockImplementation(async () => new Response('second picture'));

    try {
      await copy.remember(models, null, {});
      expect(memory.stored()?.models).toEqual(models);
      await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
      answerFirst(new Response('first picture'));

      await vi.waitFor(() => expect(pictures.size).toBe(2));
      expect(fetch.mock.calls.map(([url]) => url)).toEqual([
        '/api/v1/library/files/first/thumbnail',
        '/api/v1/library/files/below-the-fold/thumbnail',
      ]);
      expect(await (await copy.preview('below-the-fold'))?.text()).toBe('second picture');
    } finally {
      fetch.mockRestore();
    }
  });

  it('keeps a displayed thumbnail for offline use', async () => {
    const { copy, memory } = setup();
    const write = vi.spyOn(memory.storage, 'writePreview');
    const picture = 'synthetic picture';
    const fetch = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValue(new Response(picture, { headers: { 'Content-Type': 'image/png' } }));
    const fileId = 'seen';

    try {
      await copy.remember([model({ preview_state: 'ready', preview_file_id: fileId })], null, {});
      await copy.rememberPicture(fileId, false);

      expect(fetch).toHaveBeenCalledTimes(1);
      expect(fetch).toHaveBeenCalledWith(
        '/api/v1/library/files/seen/thumbnail',
        expect.objectContaining({ cache: 'force-cache' }),
      );
      expect(write).toHaveBeenCalledWith(
        fileId,
        expect.objectContaining({ size: picture.length, type: 'image/png' }),
      );
    } finally {
      fetch.mockRestore();
    }
  });

  it('dates the offline banner from what it kept, after the app was opened anew', async () => {
    const stored = { models: [model()], contents: null, tags: {}, savedAt: 1000 };

    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: DEVICE_STORAGE, useValue: memoryStorage(stored).storage },
      ],
    });
    TestBed.inject(DeviceCopy);

    await vi.waitFor(() => expect(TestBed.inject(Connection).loadedAt()).toBe(1000));
  });

  it('keeps what a part last said when it doesn’t load', async () => {
    const { copy, memory } = setup();
    const ready = { state: 'ready' as const, value: null };
    const answer = {
      model_id: 'model-1',
      prints: ready,
      plan: ready,
      pieces: ready,
      filament: ready,
      files: ready,
    };

    await copy.remember([model()], null, {});
    copy.rememberFacts([answer]);
    copy.rememberFacts([{ ...answer, prints: { state: 'unavailable', value: null } }]);
    await copy.remember([model()], null, {});

    expect(memory.stored()?.tiles?.['model-1'].facts.prints.state).toBe('ready');
  });

  it('is emptied by signing out, and nothing under way is written back', async () => {
    const { copy, memory } = setup();

    await copy.remember([model()], null, {});
    const late = copy.remember([model({ id: 'late' })], null, {});

    TestBed.inject(SessionCache).clear();
    await late;
    await copy.forget();

    expect(memory.stored()).toBeNull();
    expect(copy.library()).toBeNull();
  });
});
