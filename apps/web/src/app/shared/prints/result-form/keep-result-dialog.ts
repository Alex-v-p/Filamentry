/** "Which result do you keep?" when both records have one (J35.13). */
import { Component, computed, signal } from '@angular/core';

import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  SurfaceRef,
  Surfaces,
  injectSurface,
} from '../../ui/surface';

export interface KeptChoice {
  attemptId: string;

  /** "Good, 4 g of Black A" */
  text: string;

  /** "You logged it at 19:52, not counted yet" */
  detail: string;
}

export interface KeepResultData {
  /** The one saved last stands first and is chosen beforehand. */
  choices: readonly KeptChoice[];
}

@Component({
  selector: 'app-keep-result-dialog',
  imports: [SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame [unsaved]="unsaved()">
      <fieldset class="col g4">
        <legend class="sr">Which result do you keep?</legend>

        @for (choice of surface.data.choices; track choice.attemptId) {
          <label class="radio">
            <input
              type="radio"
              name="kept-result"
              [checked]="chosen() === choice.attemptId"
              (change)="chosen.set(choice.attemptId)"
            />

            <span>
              {{ choice.text }}
              <span class="s m block">{{ choice.detail }}</span>
            </span>
          </label>
        }
      </fieldset>

      <p class="m">It’s filled in, and you confirm it once more.</p>

      <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">
        Cancel
      </button>

      <button surfaceMain type="button" class="btn pri" (click)="surface.close(chosen())">
        Merge
      </button>
    </app-surface-frame>
  `,
})
class KeepResultDialog {
  protected readonly surface = injectSurface<KeepResultData, string>();

  private readonly firstChoice = this.surface.data.choices[0].attemptId;

  protected readonly chosen = signal(this.firstChoice);

  protected readonly unsaved = computed(() =>
    this.chosen() === this.firstChoice ? null : 'The two prints aren’t merged yet.',
  );
}

export function openKeepResultDialog(surfaces: Surfaces, data: KeepResultData): SurfaceRef<string> {
  return surfaces.open<KeepResultDialog, KeepResultData, string>(KeepResultDialog, {
    kind: 'dialog',
    title: 'Which result do you keep?',
    data,
    // The form under it stays as it is.
    keepsBelow: true,
  });
}
