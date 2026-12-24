/**
 * Empties the copy of the library that this device keeps for when Filamentry can't be reached.
 * Small and on its own: it is part of the first download, so that signing out empties the copy
 * also when the library was never opened.
 */
import { EnvironmentProviders, inject, provideEnvironmentInitializer } from '@angular/core';

import { SessionCache } from '../../../core/data/session-cache';

export const DEVICE_COPY_DATABASE = 'filamentry-library';

export function deleteDeviceCopy(): Promise<void> {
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
