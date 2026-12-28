import { Component, inject, linkedSignal } from '@angular/core';
import { firstValueFrom, map, tap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Connection } from '../../../core/shell/connection';
import { LoadContent, LoadState } from '../../../shared/ui/feedback';
import { SwitchField, createImmediateSave } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';
import { ask } from '../ask-dialog';
import { SectionTitle } from '../section-title';
import { SettingRow } from '../setting-row';

/** The one AI switch of this version: no screen asks AI for anything new yet. */
@Component({
  selector: 'app-ai-section',
  imports: [LoadContent, LoadState, SectionTitle, SettingRow, SwitchField],
  host: { class: 'col g8' },
  template: `
    <h2 class="t2" appSectionTitle="ai">AI</h2>

    <app-load-state
      variant="part"
      [resource]="controls"
      failedTitle="Your AI settings didn’t load"
      safeText="Nothing was changed."
      what="Loading your AI settings"
    >
      <ng-template appLoadContent>
        <app-setting-row
          title="Use AI"
          text="Search, filament and planning work without it. Written answers, search by meaning and new tag suggestions aren’t part of this version."
        >
          <app-switch-field
            label="Use AI"
            hideLabel
            [(checked)]="showsEnabled"
            [saveStatus]="enabled.status()"
            [saveProblem]="enabled.problem()"
            [unavailable]="connection.isOffline() ? 'Needs a connection' : null"
            (checkedChange)="setEnabled($event)"
          />
        </app-setting-row>
      </ng-template>
    </app-load-state>
  `,
})
export class AiSection {
  private readonly api = inject(ApiClient);

  private readonly surfaces = inject(Surfaces);

  protected readonly connection = inject(Connection);

  protected readonly controls = createResource({
    params: () => 'settings-ai',
    load: () => this.api.get('/api/v1/ai/controls'),
  });

  protected readonly enabled = createImmediateSave<boolean>({
    id: 'settings-ai-switches',
    name: 'Your AI settings',
    current: () => this.controls.data()?.enabled ?? false,
    version: () => this.controls.data()?.version ?? null,
    send: (isEnabled, idempotencyKey) => {
      const store = this.controls.setter();
      const body = { ...this.controls.data()!, enabled: isEnabled };

      return this.api.put('/api/v1/ai/controls', { body, idempotencyKey }).pipe(tap(store));
    },
    readNewest: () => {
      const store = this.controls.setter();

      return this.api.get('/api/v1/ai/controls').pipe(
        tap(store),
        map((controls) => controls.enabled),
      );
    },
  });

  /** What the switch shows. It flips before the question, so "no" has to put it back. */
  protected readonly showsEnabled = linkedSignal(() => this.enabled.state());

  /** Turning AI off asks first, because running work stops (F23.11). */
  protected async setEnabled(isEnabled: boolean): Promise<void> {
    if (!isEnabled && !(await this.askToTurnOff())) {
      this.showsEnabled.set(this.enabled.state());
      return;
    }

    this.enabled.set(isEnabled);
  }

  private async askToTurnOff(): Promise<boolean> {
    const waiting = await this.waitingJobs();
    const cancelled =
      waiting === 0
        ? ''
        : waiting === 1
          ? ' 1 waiting job is cancelled.'
          : ` ${waiting} waiting jobs are cancelled.`;

    return ask(this.surfaces, {
      title: 'Turn AI off?',
      paragraphs: [
        'AI stops working. If it is checking the camera picture, the print running now is not ' +
          'checked further.',
        `Tags and summaries you accepted stay.${cancelled}`,
      ],
      stay: 'Keep AI on',
      go: 'Turn AI off',
    });
  }

  /** 0 also when it can't be read: the question then names no number. */
  private async waitingJobs(): Promise<number> {
    try {
      const status = await firstValueFrom(this.api.get('/api/v1/ai/status'));

      return Object.values(status.queued).reduce((sum, count) => sum + count, 0);
    } catch {
      return 0;
    }
  }
}
