import { InjectionToken, computed, inject, signal } from '@angular/core';

import { SurfaceOpener, SurfaceRef } from '../../surface';

/**
 * Opens the lists, calendars and dialogs of the forms: the `Surfaces` service in the app, a fake in
 * tests. Their contents read their data with `injectSurface()`.
 */
export const FORM_SURFACES = new InjectionToken<SurfaceOpener>('FORM_SURFACES');

/** The one list or calendar that belongs to a field. Create in an injection context. */
export function createPicker() {
  const surfaces = inject(FORM_SURFACES);
  const current = signal<SurfaceRef<unknown> | null>(null);
  const isOpen = computed(() => current()?.isOpen() ?? false);

  return {
    isOpen,

    /** Resolves with what was chosen; undefined when the old value stays. */
    async open<Result>(
      show: (surfaces: SurfaceOpener) => SurfaceRef<Result>,
    ): Promise<Result | undefined> {
      if (isOpen()) {
        return undefined;
      }

      const surface = show(surfaces);

      current.set(surface);

      return surface.closed;
    },

    /** At once: the field has the focus again when this returns. */
    close: () => current()?.close(),
  };
}

export type Picker = ReturnType<typeof createPicker>;
