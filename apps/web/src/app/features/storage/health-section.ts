import { Component, computed, inject, input } from '@angular/core';

import { Clock } from '../../core/format/clock';
import { Button } from '../../shared/ui/button/button';
import { Status } from '../../shared/ui/feedback/status';
import { SubmitFeedback, SubmitSummary } from '../../shared/ui/forms';
import { Icon } from '../../shared/ui/icon/icon';
import { Health, HealthContext, healthRows } from './health-rows';

/** Whether every part of Filamentry works. */
@Component({
  selector: 'app-health-section',
  imports: [Button, Icon, Status, SubmitSummary],
  host: { class: 'col g12' },
  template: `
    <div class="row sp wrap">
      <h2 class="t2" tabindex="-1">System health</h2>

      <button
        appButton
        [busy]="isChecking()"
        busyText="Checking"
        (click)="feedback().submit()"
      >
        <app-icon name="reset" />
        Check now
      </button>
    </div>

    <app-submit-summary [feedback]="feedback()" />

    <ul class="panel px-4 min-[900px]:px-5">
      @for (row of rows(); track row.name) {
        <li class="row g16 flex-wrap border-line py-3 not-first:border-t">
          <div class="grow min-w-0">
            <p class="b">{{ row.name }}</p>

            @if (row.detail) {
              <p class="s m">{{ row.detail }}</p>
            }
          </div>

          <app-status class="max-w-full" [kind]="row.kind" [icon]="row.icon" [words]="row.words" />
        </li>
      }
    </ul>
  `,
})
export class HealthSection {
  readonly health = input.required<Health>();

  readonly folderCount = input<number>();

  readonly source = input<HealthContext['source']>();

  readonly ai = input<HealthContext['ai']>();

  readonly isChecking = input(false);

  readonly feedback = input.required<SubmitFeedback>();

  private readonly clock = inject(Clock);

  protected readonly rows = computed(() =>
    healthRows(this.health(), {
      source: this.source(),
      ai: this.ai(),
      folderCount: this.folderCount(),
      nowMs: this.clock.now(),
    }),
  );
}
