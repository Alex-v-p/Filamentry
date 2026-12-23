import { Injectable, Type, inject, signal } from '@angular/core';

import type { SurfaceOptions, SurfaceRef } from '../../shared/ui/surface/surface-types';
import { SURFACE_OPENER } from './shell-sources';

/**
 * Opens the shell's menu and shortcuts list, and lets their content close itself. Only one
 * floats at a time, so one reference is enough.
 */
@Injectable({ providedIn: 'root' })
export class SurfaceHost {
  private readonly opener = inject(SURFACE_OPENER, { optional: true });

  private current: SurfaceRef<unknown> | null = null;

  private readonly openOrigin = signal<HTMLElement | null>(null);

  private readonly openContent = signal<Type<unknown> | null>(null);

  /** The control whose surface is open. */
  readonly origin = this.openOrigin.asReadonly();

  /** The component shown in the open surface. */
  readonly content = this.openContent.asReadonly();

  open<Component>(component: Type<Component>, options: SurfaceOptions<undefined>): void {
    this.close();

    const surface = this.opener?.open<Component, undefined, unknown>(component, options) ?? null;

    this.current = surface;
    this.openOrigin.set(surface ? (options.origin ?? null) : null);
    this.openContent.set(surface ? component : null);

    void surface?.closed.then(() => {
      if (this.current === surface) {
        this.current = null;
        this.openOrigin.set(null);
        this.openContent.set(null);
      }
    });
  }

  close(): void {
    this.current?.close();
    this.current = null;
    this.openOrigin.set(null);
    this.openContent.set(null);
  }
}
