import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { SessionCache } from '../../../core/data/session-cache';
import { DeviceCopy, MOST_MODELS_KEPT } from './device-copy';
import { DEVICE_STORAGE, DeviceStorage, StoredLibrary } from './device-storage';
import { model } from './library-testing';

function memoryStorage() {
  let library: StoredLibrary | null = null;

  const storage: DeviceStorage = {
    read: async () => library,
    write: async (next) => void (library = next),
    readPreview: async () => null,
    writePreview: async () => undefined,
    keepPreviews: async () => undefined,
    clear: async () => void (library = null),
  };

  return { storage, stored: () => library };
}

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
