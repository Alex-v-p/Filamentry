/**
 * Empties the copy of the library that this device keeps for when Filamentry can't be reached.
 * Small and on its own: it is part of the first download, so that signing out empties the copy
 * also when the library was never opened.
 */
import { EnvironmentProviders, inject, provideEnvironmentInitializer } from '@angular/core';

import { SessionCache } from '../../../core/data/session-cache';

export const DEVICE_COPY_DATABASE = 'filamentry-library';

/** Says without opening the database whether there is a copy, for the first page after a reload. */
const MARKER_KEY = 'filamentry.library-kept';

export function hasDeviceCopy(): boolean {
  try {
    return localStorage.getItem(MARKER_KEY) !== null;
  } catch {
    return false;
  }
}

export function markDeviceCopy(): void {
  try {
    localStorage.setItem(MARKER_KEY, 'yes');
  } catch {
    // Without storage the first page waits for the session as long as it takes.
  }
}

function unmarkDeviceCopy(): void {
  try {
    localStorage.removeItem(MARKER_KEY);
  } catch {
    // Nothing was marked then.
  }
}

export function deleteDeviceCopy(): Promise<void> {
  unmarkDeviceCopy();

  return new Promise((resolve) => {
    if (typeof indexedDB === 'undefined') {
      resolve();
      return;
    }

    const request = indexedDB.deleteDatabase(DEVICE_COPY_DATABASE);

    request.onsuccess = request.onerror = request.onblocked = () => resolve();
  });
}

export function provideDeviceCopyClearing(): EnvironmentProviders {
  return provideEnvironmentInitializer(() => {
    inject(SessionCache).register(() => void deleteDeviceCopy());
  });
}
