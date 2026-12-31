/** Where the device keeps the copy of the library: IndexedDB, which survives closing the browser. */
import { InjectionToken } from '@angular/core';

import { DEVICE_COPY_DATABASE, deleteDeviceCopy } from './clear-device-copy';
import type { KeptFacts } from './kept-facts';
import type { CatalogueContents, ModelSummary, SavedSearch } from './library-types';
import type { KeptTile } from './tile-facts';

export interface StoredLibrary {
  /** The models loaded last come first. */
  models: ModelSummary[];

  contents: CatalogueContents | null;

  /** Tag id to label, to filter on a tag without the server. */
  tags: Record<string, string>;

  /** Model id to its total grams, only where the total is complete; for "Least filament first". */
  grams?: Record<string, string>;

  /** Model id to what its tile last showed about prints, plan, filament and files. */
  tiles?: Record<string, KeptTile>;

  /** What the server last said about filament, for the filters without a connection. */
  facts?: KeptFacts;

  /** With their filters, so that a saved search opens without the server. */
  searches?: SavedSearch[];

  /**
   * How far the recording's clock is from this device's, which demo prints are dated by. Also 0
   * with a printer of one's own.
   */
  demoClockOffsetMs?: number;

  /** When the server last answered, in milliseconds since 1970. */
  savedAt: number;
}

export interface DeviceStorage {
  read(): Promise<StoredLibrary | null>;
  write(library: StoredLibrary): Promise<void>;
  readPreview(fileId: string): Promise<Blob | null>;
  writePreview(fileId: string, picture: Blob): Promise<void>;
  /** Drops the pictures that no kept model shows any more. */
  keepPreviews(fileIds: ReadonlySet<string>): Promise<void>;
  clear(): Promise<void>;
}

const LIBRARY_STORE = 'library';

const PREVIEW_STORE = 'previews';

const LIBRARY_KEY = 'current';

export const DEVICE_STORAGE = new InjectionToken<DeviceStorage>('DEVICE_STORAGE', {
  providedIn: 'root',
  factory: indexedDbStorage,
});

function indexedDbStorage(): DeviceStorage {
  /**
   * One database per operation, closed at once, so that signing out can delete it. Storage can
   * be blocked or full; the library then works without a copy.
   */
  async function run<Result>(
    store: string,
    mode: IDBTransactionMode,
    act: (objects: IDBObjectStore) => IDBRequest<Result> | void,
  ): Promise<Result | null> {
    if (typeof indexedDB === 'undefined') {
      return null;
    }

    try {
      const database = await open();

      return await new Promise<Result | null>((resolve, reject) => {
        const transaction = database.transaction(store, mode);
        const request = act(transaction.objectStore(store));

        transaction.oncomplete = () => {
          database.close();
          resolve(request ? (request.result ?? null) : null);
        };
        transaction.onerror = transaction.onabort = () => {
          database.close();
          reject(transaction.error);
        };
      });
    } catch {
      return null;
    }
  }

  return {
    read: () => run<StoredLibrary>(LIBRARY_STORE, 'readonly', (all) => all.get(LIBRARY_KEY)),
    write: async (library) => {
      await run(LIBRARY_STORE, 'readwrite', (all) => void all.put(library, LIBRARY_KEY));
    },
    readPreview: (fileId) => run<Blob>(PREVIEW_STORE, 'readonly', (all) => all.get(fileId)),
    writePreview: async (fileId, picture) => {
      await run(PREVIEW_STORE, 'readwrite', (all) => void all.put(picture, fileId));
    },
    keepPreviews: async (fileIds) => {
      await run(PREVIEW_STORE, 'readwrite', (all) => {
        const keys = all.getAllKeys();

        keys.onsuccess = () => {
          for (const key of keys.result) {
            if (!fileIds.has(String(key))) {
              all.delete(key);
            }
          }
        };
      });
    },
    clear: deleteDeviceCopy,
  };
}

function open(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DEVICE_COPY_DATABASE, 1);

    request.onupgradeneeded = () => {
      request.result.createObjectStore(LIBRARY_STORE);
      request.result.createObjectStore(PREVIEW_STORE);
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}
