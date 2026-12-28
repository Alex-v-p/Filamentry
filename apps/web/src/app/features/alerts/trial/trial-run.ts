import { Component, computed, input, output } from '@angular/core';

import { Button } from '../../../shared/ui/button/button';
import { formatDuration } from '../../../core/format/duration';
import { SampleMark } from '../../../shared/ui/numbers/sample-mark';
import { BLOCKS, Trial, reason } from './trial-words';

@Component({
  selector: 'app-trial-run',
  imports: [Button, SampleMark],
  host: { class: 'panel col g12 p-4' },
  template: `
    @if (trial().current_run; as run) {
      <div class="row wrap g8">
        <h2 class="t3">{{ run.state === 'stopped' ? 'Trial stopped' : headline() }}</h2>

        @if (run.sample) {
          <app-sample-mark />
        }
      </div>

      <p role="status">Processed {{ run.done }} of {{ run.total }} pictures</p>

      @if (run.state === 'running') {
        @if (run.total > 0) {
          <progress
            class="w-full accent-ink"
            aria-label="Trial progress"
            [attr.aria-valuetext]="run.done + ' of ' + run.total + ' pictures processed'"
            [value]="run.done"
            [max]="run.total"
          ></progress>
        }

        @if (duration(run.left_s); as left) {
          <p class="s m">About {{ left }} left</p>
        }
      } @else if (stopReason(run.stop_reason); as why) {
        <p>{{ why }}</p>
      }

      <div class="row wrap g8">
        @if (run.state === 'stopped') {
          <button
            appButton
            kind="primary"
            [saving]="saving()"
            [unavailable]="!!blocked()"
            reasonId="trial-continue-reason"
            (click)="action.emit('continue')"
          >
            Continue from {{ run.done }}
          </button>

          <button appButton [unavailable]="saving()" (click)="leave.emit()">Leave it</button>
        } @else {
          <button appButton [unavailable]="saving()" (click)="action.emit('cancel')">
            {{ trial().result ? 'Cancel this run' : 'Cancel trial' }}
          </button>
        }
      </div>

      @if (blocked(); as why) {
        <p class="s m" id="trial-continue-reason">{{ why }}</p>
      }
    }
  `,
})
export class TrialRun {
  readonly trial = input.required<Trial>();

  readonly saving = input(false);

  readonly action = output<'continue' | 'cancel'>();

  readonly leave = output<void>();

  protected readonly duration = formatDuration;

  protected stopReason(value: NonNullable<Trial['current_run']>['stop_reason']): string | null {
    const words = reason(value);

    if (!words) {
      return null;
    }

    return words[0].toUpperCase() + words.slice(1) + '.';
  }

  protected readonly headline = computed(() => {
    const trial = this.trial();
    const run = trial.current_run;

    if (run?.sample) {
      return 'Showing the example trial';
    }

    return trial.kind === 'sample' && run
      ? `Checking ${run.total} sample pictures`
      : 'Checking your pictures';
  });

  protected readonly blocked = computed(() => {
    const trial = this.trial();

    return trial.current_run?.state === 'stopped' && trial.run_blocked_by
      ? BLOCKS[trial.run_blocked_by]
      : null;
  });
}
