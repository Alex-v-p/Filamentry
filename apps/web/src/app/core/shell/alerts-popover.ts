/** What the bell opens: up to three alerts to check. */
import { Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';
import { forkJoin, map } from 'rxjs';

import { Button } from '../../shared/ui/button/button';
import { Icon } from '../../shared/ui/icon/icon';
import type { IconName } from '../../shared/ui/icon/icons';
import { DemoMark } from '../../shared/ui/numbers/demo-mark';
import { SurfaceFrame, injectSurface } from '../../shared/ui/surface';
import { ApiClient } from '../api/api-client';
import type { components } from '../api/generated/api';
import type { HomeAlerts } from '../api/quick-contracts';
import { createResource } from '../data/resource';
import { formatTime } from '../format/instant';
import { AlertSnapshotMarks } from './alert-snapshot-marks';
import { Connection } from './connection';
import { ALERT_COUNT } from './shell-sources';

type AlertView = components['schemas']['AlertView'];

const SHOWN = 3;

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
  summary: Partial<HomeAlerts>;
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
  imports: [Button, DemoMark, Icon, RouterLink, SurfaceFrame],
  templateUrl: './alerts-popover.html',
})
export class AlertsPopover {
  private readonly api = inject(ApiClient);

  protected readonly marks = inject(AlertSnapshotMarks);

  private readonly alertCount = inject(ALERT_COUNT);

  protected readonly connection = inject(Connection);

  protected readonly surface = injectSurface();

  protected readonly newest = createResource<boolean, Newest>({
    params: () => true,
    load: () =>
      forkJoin({
        check: this.api.get('/api/v1/alerts', { query: { to_look_at: true, limit: SHOWN } }),
        summary: this.api.get('/api/v1/alerts/summary'),
      }).pipe(map(({ check, summary }) => ({ rows: check.items, summary }))),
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

  protected markAllSeen(origin: HTMLElement): void {
    const asOf = this.newest.data()?.summary.as_of;

    if (asOf) {
      this.marks.mark(asOf, origin, () => this.newest.reload());
    }
  }

  protected openInbox(): void {
    this.surface.close();
  }
}
