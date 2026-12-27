/** "Enter when it ends" (board K27.11): what you know about a print the app can't see. */
import { Component, inject, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { SaveActions } from '../../../core/saves/save-actions';
import { Button } from '../../../shared/ui/button/button';
import { resolveLocalTime } from '../../../shared/ui/forms/values/local-time';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import { ProjectChanges } from '../data/project-changes';

@Component({
  selector: 'app-print-end-dialog',
  imports: [Button, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      <label class="col g4">
        <span class="b">Ends about</span>

        <input
          #when
          type="datetime-local"
          class="input"
          data-surface-focus
          [attr.aria-describedby]="problem() ? 'end-problem' : null"
        />
      </label>

      @if (problem(); as why) {
        <p id="end-problem" class="s" style="color: var(--bad)" role="alert">{{ why }}</p>
      }

      <p class="s m">Marked as entered by you. The printer’s own time replaces it.</p>

      <button appButton surfaceOther (click)="surface.requestClose()">Cancel</button>

      <button appButton surfaceMain kind="primary" (click)="save(when.value)">Save time</button>
    </app-surface-frame>
  `,
})
export class PrintEndDialog {
  protected readonly surface = injectSurface<{ attemptId: string }>();

  private readonly api = inject(ApiClient);

  private readonly changes = inject(ProjectChanges);

  private readonly saves = inject(SaveActions);

  protected readonly problem = signal<string | null>(null);

  /**
   * The field holds a time on the owner's wall clock, `YYYY-MM-DDTHH:MM`. The server refuses a
   * past one: its clock can differ from this device's.
   */
  protected save(value: string): void {
    const [day, time] = value.split('T');

    if (!day || !time) {
      this.problem.set('Choose a date and time.');
      return;
    }

    const resolved = resolveLocalTime(day, time.slice(0, 5));

    if (!resolved.exists) {
      this.problem.set('The clock skips this time. Choose a later one.');
      return;
    }

    const attemptId = this.surface.data.attemptId;

    this.surface.close();

    void this.saves.run({
      doing: 'saving the end time',
      notDone: 'The time isn’t saved.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/planner/prints/{attempt_id}/ends', {
          path: { attempt_id: attemptId },
          body: { ends_at: resolved.instant },
          idempotencyKey,
        }),
      done: () => {
        this.changes.changed();

        return { text: `Times updated from ${time.slice(0, 5)}` };
      },
    });
  }
}
