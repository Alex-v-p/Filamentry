/** What the bell opens: the three newest alerts, board G60. */
import { Component, computed, inject } from '@angular/core';
import { Observable, forkJoin, map, of } from 'rxjs';

import { Icon } from '../../shared/ui/icon/icon';
import type { IconName } from '../../shared/ui/icon/icons';
import { DemoMark } from '../../shared/ui/numbers/demo-mark';
import { SurfaceFrame, injectSurface } from '../../shared/ui/surface';
import { ApiClient } from '../api/api-client';
import type { components } from '../api/generated/api';
import { createResource } from '../data/resource';
import { formatTime } from '../format/instant';
import { SaveActions } from '../saves/save-actions';
import { Connection } from './connection';
import { ALERT_COUNT } from './shell-sources';

type AlertView = components['schemas']['AlertView'];

const SHOWN = 3;

/** Enough to find alerts that closed by themselves, to fill up to three. */
const RECENT = 20;

const ICONS: Record<AlertView['category'], IconName> = {
  visual_failure: 'warn',
  printer_failure: 'x',
  needs_attention: 'printer',
  camera_interrupted: 'camoff',
  telemetry_interrupted: 'nolink',
  temperature: 'warn',
  finish_shifted: 'clock',
  low_stock: 'spool',
  print_finished: 'check',
  print_ended_unknown: 'q',
  print_cancelled: 'x',
  visit_moved: 'clock',
  folder_out_of_reach: 'nolink',
};

interface Newest {
  rows: AlertView[];

  /** When the list was read: "Mark all as seen" covers what was new by then. */
  asOf: string;

  newCount: number;

  mutedFailure: AlertView | null;
}

/** The new ones first; with fewer than three, recent ones that closed by themselves fill up. */
export function newestAlerts(
  fresh: readonly AlertView[],
  recent: readonly AlertView[],
): AlertView[] {
  const ids = new Set(fresh.map((alert) => alert.id));
  const closed = recent.filter((alert) => alert.closed_by === 'problem' && !ids.has(alert.id));

  return [...fresh, ...closed].slice(0, SHOWN);
}

/** The state words of G60; the other states belong to the Alerts page. */
export function alertState(alert: AlertView): { icon: IconName; words: string } | null {
  if (alert.state === 'back') {
    return { icon: 'clock', words: 'Back, still open' };
  }

  if (alert.category === 'visual_failure' && alert.answer === null) {
    return { icon: 'eye', words: 'Not reviewed' };
  }

  return null;
}

@Component({
  selector: 'app-alerts-popover',
  imports: [DemoMark, Icon, SurfaceFrame],
  templateUrl: './alerts-popover.html',
})
export class AlertsPopover {
  private readonly api = inject(ApiClient);

  private readonly saves = inject(SaveActions);

  private readonly alertCount = inject(ALERT_COUNT);

  protected readonly connection = inject(Connection);

  protected readonly surface = injectSurface();

  protected readonly formatTime = formatTime;

  protected readonly newest = createResource<boolean, Newest>({
    params: () => this.alertCount.failuresWhileMuted() > 0,
    load: (hasMutedFailure) => this.load(hasMutedFailure),
  });

  protected readonly mutedFailures = this.alertCount.failuresWhileMuted;

  protected readonly rows = computed(() =>
    (this.newest.data()?.rows ?? []).map((alert) => ({
      alert,
      icon: ICONS[alert.category],
      time: formatTime(alert.started_at),
      state: alertState(alert),
    })),
  );

  protected markAllSeen(): void {
    const asOf = this.newest.data()?.asOf;

    if (!asOf) {
      return;
    }

    void this.saves.run({
      doing: 'marking the alerts as seen',
      notDone: 'The alerts aren’t marked as seen.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/alerts/seen', { body: { as_of: asOf }, idempotencyKey }),
      done: () => {
        this.newest.reload();
        this.alertCount.refresh?.();
      },
    });
  }

  private load(hasMutedFailure: boolean): Observable<Newest> {
    // Only a list asked for by kind holds the muted ones.
    const failures: Observable<AlertView | null> = hasMutedFailure
      ? this.api
          .get('/api/v1/alerts', { query: { kind: ['printer_failure'], limit: RECENT } })
          .pipe(map(({ items }) => items.find((alert) => alert.is_muted) ?? null))
      : of(null);

    return forkJoin({
      fresh: this.api.get('/api/v1/alerts', { query: { new_only: true, limit: SHOWN } }),
      recent: this.api.get('/api/v1/alerts', { query: { limit: RECENT } }),
      mutedFailure: failures,
    }).pipe(
      map(({ fresh, recent, mutedFailure }) => ({
        rows: newestAlerts(fresh.items, recent.items),
        asOf: fresh.as_of,
        newCount: fresh.total,
        mutedFailure,
      })),
    );
  }
}
