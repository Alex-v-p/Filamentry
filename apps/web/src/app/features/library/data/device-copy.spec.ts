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
