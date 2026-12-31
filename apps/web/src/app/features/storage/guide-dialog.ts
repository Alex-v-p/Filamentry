import { Component, ElementRef, computed, inject, signal, viewChild } from '@angular/core';

import { Button } from '../../shared/ui/button/button';
import { Clipboard } from '../../shared/ui/feedback/clipboard';
import { Note } from '../../shared/ui/feedback/note';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../shared/ui/surface';
import { Toasts } from '../../shared/ui/toast';
import { GuideLink } from '../guide/guide-link';
import { BackupChoice, choiceDetail, choiceTitle, restoreWarning } from './backup-words';
import { GuideKind, guideSteps, stepsAsText } from './guide-steps';

export interface GuideData {
  kind: GuideKind;

  /** The backups to go back to; only for `restore`. */
  choices: readonly BackupChoice[];

  nowMs: number;
}

/** How to back up or to restore, as steps to carry out on the server. */
@Component({
  selector: 'app-storage-guide-dialog',
  imports: [Button, GuideLink, Note, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      <div class="col g16">
        @if (data.kind === 'new-server') {
          <p class="s m">
            There is no backup on this server yet. This is how you use one from another disk.
          </p>
        }

        @if (data.kind === 'restore') {
          <fieldset class="col g8 m-0 border-0 p-0">
            <legend class="lab mb-1 p-0">Go back to</legend>

            @for (choice of data.choices; track choice.name) {
              <label class="radio">
                <input
                  type="radio"
                  name="storage-backup"
                  [checked]="choice.name === chosenName()"
                  (change)="chosenName.set(choice.name)"
                />

                <span>
                  {{ title(choice) }}<br />

                  <span class="s m">{{ detail(choice) }}</span>
                </span>
              </label>
            }
          </fieldset>

          @if (warning(); as lost) {
            <app-note kind="warn" [heading]="lost.heading" [body]="lost.body" />
          }

          <p>
            <app-guide-link section="new-server">New or broken server?</app-guide-link>
          </p>
        }

        <ol #list class="col g12 m-0 list-none p-0">
          @for (step of steps(); track $index) {
            <li class="row top g16">
              <span class="b w-4 flex-none">{{ $index + 1 }}</span>

              <span class="col g8 grow min-w-0">
                <span>{{ step.text }}</span>

                @if (step.command) {
                  <code class="panel b block px-2.5 py-2 break-all select-all">
                    {{ step.command }}
                  </code>
                }
              </span>
            </li>
          }
        </ol>

        <p>
          <app-guide-link [section]="data.kind">More in the setup guide</app-guide-link>
        </p>
      </div>

      <button surfaceOther appButton (click)="copy()">Copy the steps</button>

      <button surfaceMain appButton kind="primary" (click)="surface.requestClose()">Close</button>
    </app-surface-frame>
  `,
})
export class GuideDialog {
  protected readonly surface = injectSurface<GuideData>();

  protected readonly data = this.surface.data;

  private readonly clipboard = inject(Clipboard);

  private readonly toasts = inject(Toasts);

  private readonly list = viewChild.required<ElementRef<HTMLElement>>('list');

  /**
   * The server says which one to choose first. After that it is the owner's choice: this window
   * keeps the list it was opened with, also when a backup is made meanwhile.
   */
  protected readonly chosenName = signal(
    this.data.choices.find((choice) => choice.is_suggested)?.name ?? null,
  );

  private readonly chosen = computed(
    () => this.data.choices.find((choice) => choice.name === this.chosenName()) ?? null,
  );

  protected readonly steps = computed(() => guideSteps(this.data.kind, this.chosen()));

  protected readonly warning = computed(() => {
    const choice = this.chosen();

    return choice ? restoreWarning(choice) : null;
  });

  protected title(choice: BackupChoice): string {
    return choiceTitle(choice, this.data.nowMs);
  }

  protected detail(choice: BackupChoice): string {
    return choiceDetail(choice, this.data.nowMs);
  }

  protected async copy(): Promise<void> {
    if (await this.clipboard.write(stepsAsText(this.steps()))) {
      this.toasts.success('Steps copied');
      return;
    }

    // Without https the browser refuses; selected text can still be copied by hand.
    window.getSelection()?.selectAllChildren(this.list().nativeElement);
  }
}
