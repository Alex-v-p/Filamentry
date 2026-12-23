import { InjectionToken, Type, inject, signal } from '@angular/core';

import { SurfaceOpener, SurfaceOptions, SurfaceRef } from '../../surface/surface-types';

/**
 * Opens the lists, calendars and dialogs of the forms. The app provides the `Surfaces` service
 * here; tests provide a fake.
 */
export const FORM_SURFACES = new InjectionToken<SurfaceOpener>('FORM_SURFACES');

/** `SurfaceOptions.data`, as the content component of a surface receives it. */
export const FORM_SURFACE_DATA = new InjectionToken<unknown>('FORM_SURFACE_DATA');

/** The only place where the contents read their data, so a different way needs one change. */
export function injectSurfaceData<Data>(): Data {
  return inject(FORM_SURFACE_DATA) as Data;
}

/** The one list or calendar that belongs to a field. Create in an injection context. */
export function createPicker() {
  const surfaces = inject(FORM_SURFACES, { optional: true });
  const isOpen = signal(false);
  let current: SurfaceRef<void> | null = null;

  return {
    isOpen: isOpen.asReadonly(),

    open<Component, Data>(component: Type<Component>, options: SurfaceOptions<Data>): void {
      if (current || !surfaces) {
        return;
      }

      const ref = surfaces.open<Component, Data>(component, options);

      current = ref;
      isOpen.set(true);

      void ref.closed.then(() => {
        current = null;
        isOpen.set(false);
      });
    },

    /** Settles after the surface is gone and gave the focus back. */
    async close(): Promise<void> {
      const closing = current;

      closing?.close();
      await closing?.closed;
    },
  };
}

export type Picker = ReturnType<typeof createPicker>;
