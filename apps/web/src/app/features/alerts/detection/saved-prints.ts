/** "Save pictures of my next print for a trial" with its saved prints (C44). */
import { Component, computed, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { keepFresh } from '../../../core/data/freshness';
import { createResource } from '../../../core/data/resource';
import { SaveActions } from '../../../core/saves/save-actions';
import { Connection } from '../../../core/shell/connection';
import { LoadContent, LoadSkeleton, LoadState } from '../../../shared/ui/feedback';
import { Surfaces, confirmDelete } from '../../../shared/ui/surface';
import { detectionLinks } from './detection-links';
import { SavedPrint, saveBlockWords, savedBlock } from './detection-words';
import { openSavePicturesDialog } from './save-pictures-dialog';
import { TrialAdd } from './trial-add';

const OFF_TEXT = 'Off. For one print at a time.';

@Component({
  selector: 'app-saved-prints',
  imports: [LoadContent, LoadSkeleton, LoadState, RouterLink],
  host: { class: 'col g16' },
  template: `
    <app-load-state
      [id]="links.saveRow"
      variant="part"
      [resource]="saved"
      failedTitle="Didn’t load"
      safeText="Whether pictures of a print are being saved is unknown."
      what="Loading the saved pictures"
    >
      <ng-template appLoadSkeleton>
        <div class="skel h-14" aria-hidden="true"></div>
      </ng-template>

      <ng-template appLoadContent>
        <div class="col g16">
          <div class="row sp g16 border-b border-line py-4">
            <div class="grow">
              <h2 class="t3" id="save-label">Save pictures of my next print for a trial</h2>

              <p class="s m" id="save-text">{{ rowText() }}</p>
            </div>

            <button
              type="button"
              class="switch"
              role="switch"
              aria-labelledby="save-label"
              aria-describedby="save-text"
              [attr.aria-checked]="!!open()"
              [attr.aria-disabled]="isLocked() || null"
              (click)="toggle($event)"
            ></button>
          </div>

          @for (item of blocks(); track item.print.id) {
            <div class="col g8">
              <p class="b" [class.text-warn]="item.block.isStopped">{{ item.block.heading }}</p>

              <p class="s m">{{ item.block.text }}</p>

              @if (item.print.in_trial > 0) {
                <p class="s">In your trial</p>
              }

              <div class="row g8 wrap">
                @if (item.block.isSaving) {
                  <button type="button" class="btn sm" (click)="stop(item.print, 'Saving stopped')">
                    Stop saving
                  </button>
                } @else if (item.print.pictures > 0) {
                  <button type="button" class="btn pri sm" (click)="use(item.print)">
                    Use in a trial
                  </button>

                  <button type="button" class="btn sm" (click)="remove(item.print, $event)">
                    Delete pictures
                  </button>
                }

                @if (item.print.state === 'disk_full' && links.storage) {
                  <a class="btn sm" [routerLink]="links.storage">Storage</a>
                }
              </div>
            </div>
          }
        </div>
      </ng-template>
    </app-load-state>
  `,
})
export class SavedPrints {
  private readonly api = inject(ApiClient);

  private readonly saves = inject(SaveActions);

  private readonly surfaces = inject(Surfaces);

  private readonly trial = inject(TrialAdd);

  private readonly connection = inject(Connection);

  /** The print that runs now, which the question then names. */
  readonly runningPrint = input<string | null>(null);

  protected readonly links = detectionLinks;

  protected readonly saved = createResource({
    params: () => true,
    load: () => this.api.get('/api/v1/ai/saved-prints'),
  });

  /** The one that waits or is being saved now; the switch is on for it. */
  protected readonly open = computed(
    () =>
      this.saved.data()?.items.find((one) => one.state === 'waiting' || one.state === 'saving') ??
      null,
  );

  protected readonly blockedText = computed(() =>
    saveBlockWords(this.saved.data()?.blocked_by ?? null),
  );

  protected readonly isLocked = computed(
    () => this.connection.isOffline() || (this.blockedText() !== null && !this.open()),
  );

  protected readonly rowText = computed(() => {
    const open = this.open();

    if (open?.state === 'waiting') {
      return `On for the next print. Up to ${Math.round(open.max_bytes / 1_000_000)} MB.`;
    }

    if (open) {
      return 'On for this print.';
    }

    return this.blockedText() ?? OFF_TEXT;
  });

  protected readonly blocks = computed(() =>
    (this.saved.data()?.items ?? []).flatMap((print) => {
      const block = savedBlock(print);
      const hasNothing = !block?.isSaving && print.pictures === 0;

      return block && !hasNothing ? [{ print, block }] : [];
    }),
  );

  constructor() {
    keepFresh(this.saved);
  }

  protected toggle(event: Event): void {
    if (this.isLocked()) {
      return;
    }

    const open = this.open();

    if (open) {
      this.stop(open, 'Nothing will be saved');
      return;
    }

    openSavePicturesDialog(
      this.surfaces,
      { runningPrint: this.runningPrint(), saved: () => this.saved.reload() },
      event.currentTarget as HTMLElement,
    );
  }

  protected stop(print: SavedPrint, words: string): void {
    void this.saves.run({
      doing: 'stopping the saving of pictures',
      notDone: 'Saving isn’t stopped.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/ai/saved-prints/{saved_print_id}/stop', {
          path: { saved_print_id: print.id },
          idempotencyKey,
        }),
      done: () => {
        this.saved.reload();

        return { text: words };
      },
      refused: () => this.saved.reload(),
    });
  }

  protected use(print: SavedPrint): void {
    this.trial.add({ savedPrintId: print.id }, () => this.saved.reload());
  }

  protected remove(print: SavedPrint, event: Event): void {
    const count = print.pictures;
    const stays = print.in_trial
      ? ` ${print.in_trial} of them ${print.in_trial === 1 ? 'is' : 'are'} in your trial and stay there.`
      : '';

    confirmDelete(this.surfaces, {
      title: count === 1 ? 'Delete this picture?' : `Delete ${count} pictures?`,
      names: [],
      consequence: `The saved pictures are removed from your server. This can’t be undone.${stays}`,
      keep: 'Keep',
      delete: count === 1 ? 'Delete picture' : `Delete ${count} pictures`,
      origin: event.currentTarget as HTMLElement,
      run: (idempotencyKey) =>
        firstValueFrom(
          this.api.post('/api/v1/ai/saved-prints/{saved_print_id}/delete', {
            path: { saved_print_id: print.id },
            idempotencyKey,
          }),
        ).then((result) => {
          this.saved.reload();

          return result;
        }),
      deletedLater: () => this.saved.reload(),
    });
  }
}
