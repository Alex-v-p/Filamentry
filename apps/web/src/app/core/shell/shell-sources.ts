/**
 * What the shell shows but other features own. Each has an empty default; the feature that owns
 * the data provides the token in app.config.ts.
 */
import { InjectionToken, Signal, signal } from '@angular/core';

import type { SurfaceOpener } from '../../shared/ui/surface/surface-types';
import type { PrinterSnapshot } from './printer-status';

/** Opens the shell's menu and dialogs: the `Surfaces` service in the app, a fake in tests. */
export const SURFACE_OPENER = new InjectionToken<SurfaceOpener>('SURFACE_OPENER');

export interface PrinterStatusSource {
  /** `null` while no printer is set up, `undefined` until that is known. */
  readonly snapshot: Signal<PrinterSnapshot | null | undefined>;
}

export const PRINTER_STATUS_SOURCE = new InjectionToken<PrinterStatusSource>(
  'PRINTER_STATUS_SOURCE',
  { providedIn: 'root', factory: () => ({ snapshot: signal(null) }) },
);

export interface CountSource {
  /** `null` while unknown. */
  readonly count: Signal<number | null>;
}

const unknownCount = (): CountSource => ({ count: signal(null) });

/** Alerts that are not handled yet. */
export const ALERT_COUNT = new InjectionToken<CountSource>('ALERT_COUNT', {
  providedIn: 'root',
  factory: unknownCount,
});

export const ARCHIVED_COUNT = new InjectionToken<CountSource>('ARCHIVED_COUNT', {
  providedIn: 'root',
  factory: unknownCount,
});

export interface BackgroundJob {
  /** For example "Reading files". */
  label: string;

  percent: number | null;

  /** The page that shows the job. */
  path: string;

  pageName: string;
}

export interface BackgroundJobSource {
  readonly running: Signal<readonly BackgroundJob[]>;
}

export const BACKGROUND_JOBS = new InjectionToken<BackgroundJobSource>('BACKGROUND_JOBS', {
  providedIn: 'root',
  factory: () => ({ running: signal([]) }),
});
