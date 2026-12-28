import { Component, inject } from '@angular/core';
import { RouterLink } from '@angular/router';
import { forkJoin } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Clock } from '../../../core/format/clock';
import { BUILT_PAGES } from '../../../core/shell/built-pages';
import { LoadContent, LoadState } from '../../../shared/ui/feedback';
import type { Watched } from '../../alerts/data/alert-types';
import {
  type DetectionPageView,
  settingsBlock,
  watchWords,
} from '../../alerts/detection/detection-words';
import { SectionTitle } from '../section-title';
import { SettingRow } from '../setting-row';
import { alertsText } from './summaries';

@Component({
  selector: 'app-alerts-section',
  imports: [LoadContent, LoadState, RouterLink, SectionTitle, SettingRow],
  host: { class: 'col g8' },
  template: `
    <h2 class="t2" appSectionTitle="alerts">Alerts</h2>

    <app-load-state
      variant="part"
      [resource]="alerts"
      failedTitle="Your alert settings didn’t load"
      safeText="Nothing was changed."
      what="Loading your alert settings"
    >
      <ng-template appLoadContent let-data>
        <app-setting-row title="Which alerts you get" [text]="textOf(data.watched)">
          <a class="btn" routerLink="/alerts/settings">Choose</a>
        </app-setting-row>

        <app-setting-row title="Camera detection" [text]="cameraText(data.detection)">
          @if (pages.cameraDetection) {
            <a class="btn" routerLink="/alerts/detection">Open</a>
          }
        </app-setting-row>
      </ng-template>
    </app-load-state>
  `,
})
export class AlertsSection {
  protected readonly pages = BUILT_PAGES;

  private readonly api = inject(ApiClient);

  private readonly clock = inject(Clock);

  protected readonly alerts = createResource({
    params: () => 'settings-alerts',
    load: () =>
      forkJoin({
        watched: this.api.get('/api/v1/inbox/watched'),
        detection: this.api.get('/api/v1/ai/detection/page'),
      }),
  });

  protected textOf(watched: Watched): string {
    return alertsText(watched, this.clock.now());
  }

  protected cameraText(detection: DetectionPageView): string {
    const current = detection.switches.find((one) => one.source === detection.source);

    if (!current) {
      return detection.source === null ? 'No printer is watched.' : 'Detection state is unknown.';
    }

    const block = settingsBlock(current.blocked_by);

    return block?.text ?? watchWords(current.is_on, current.changed_at, current.source);
  }
}
