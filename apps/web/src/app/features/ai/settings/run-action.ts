import { Component, computed, inject, input } from '@angular/core';

import { AiState } from '../../../core/ai/ai-state';
import { Connection } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import { AiSettingsActions } from './ai-settings-actions';
import { RunRow, TASK, actionBlock, actionLabel } from './run-words';

@Component({
  selector: 'app-ai-run-action',
  imports: [Button],
  host: { class: 'col g4' },
  template: `
    @if (run().id; as id) {
      @if (run().button !== 'details') {
        <button
          appButton
          [kind]="inDetails() ? 'primary' : 'normal'"
          [attr.aria-label]="label() + ' for ' + task[run().sort]"
          [busy]="actions.isSaving(id) || actions.isRefreshingRun(id)"
          [busyText]="null"
          [unavailable]="!!reason() || actions.busy() || actions.isRefreshingRun(id)"
          [reasonId]="reason() ? reasonId() : null"
          (click)="actions.actOnRun(run())"
        >
          {{ label() }}
        </button>

        @if (reason(); as text) {
          <p class="s m" [id]="reasonId()">{{ text }}</p>
        }
      }
    }
  `,
})
export class AiRunAction {
  readonly run = input.required<RunRow>();
  readonly inDetails = input(false);

  private readonly ai = inject(AiState);
  private readonly connection = inject(Connection);

  protected readonly actions = inject(AiSettingsActions);
  protected readonly task = TASK;
  protected readonly label = computed(() => actionLabel(this.run(), this.inDetails()));
  protected readonly reason = computed(() =>
    this.connection.isOffline()
      ? 'Needs a connection'
      : actionBlock(this.run(), this.ai.settings.data()?.ai_on === false),
  );
  protected readonly reasonId = computed(
    () => `${this.inDetails() ? 'detail' : 'latest'}-${this.run().id}-reason`,
  );
}
