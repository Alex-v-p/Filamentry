/** "Save pictures of your next print?": the size and the day (C44.2, C44.16). */
import { Component, computed, inject, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { formatDate } from '../../../core/format/instant';
import { DateField, TextField, injectLocalNow } from '../../../shared/ui/forms';
import { addDays } from '../../../shared/ui/forms/values/local-time';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOpener,
  SurfaceOther,
  injectSurface,
} from '../../../shared/ui/surface';
import { injectDialogSave } from './dialog-save';

export interface SavePicturesData {
  /** The print that runs now; null when the next one is meant. */
  runningPrint: string | null;

  saved: () => void;
}

const MB = 1_000_000;

const DEFAULT_MB = '100';

const DEFAULT_DAYS = 16;

const MOST_DAYS = 90;

@Component({
  selector: 'app-save-pictures-dialog',
  imports: [DateField, SurfaceFrame, SurfaceMain, SurfaceOther, TextField],
  template: `
    <app-surface-frame [problem]="saving.problem()" [unsaved]="unsaved()">
      <!-- Locked while nobody knows what became of these values. -->
      <div class="col g16" [attr.inert]="saving.unanswered() ? '' : null">
        @if (data.runningPrint; as print) {
          <p class="b">{{ print }}, from now on</p>
        }

        <p>
          Every 30 s one picture is saved while the print runs, not while it is paused. Saving
          doesn’t check them. They are stored only on your server. In a trial your own AI computer
          reads them.
        </p>

        <app-text-field
          label="Stop at (MB)"
          inputmode="numeric"
          hint="100 MB is about 2,000 pictures, 16 h of printing."
          [mistake]="sizeMistake()"
          [(value)]="size"
        />

        <app-date-field
          label="Delete them on"
          hint="Pictures you use in a trial stay with that trial."
          [earliest]="today()"
          [latest]="latest()"
          [mistake]="dayMistake()"
          [(value)]="day"
        />
      </div>

      <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">
        {{ saving.unanswered() ? 'Close' : 'Cancel' }}
      </button>

      <!-- One element for both, because the frame takes only one main button. -->
      <span surfaceMain class="contents">
        @if (saving.unanswered()) {
          <button
            type="button"
            class="btn pri"
            data-check-again
            [attr.aria-busy]="saving.isChecking() || null"
            (click)="saving.checkAgain()"
          >
            Check again
          </button>
        } @else {
          <button
            type="button"
            class="btn pri"
            [attr.aria-busy]="surface.saving() || null"
            [attr.aria-disabled]="sizeMistake() || dayMistake() ? true : null"
            (click)="save()"
          >
            Save its pictures
          </button>
        }
      </span>
    </app-surface-frame>
  `,
})
class SavePicturesDialog {
  protected readonly surface = injectSurface<SavePicturesData, true>();

  protected readonly data = this.surface.data;

  private readonly api = inject(ApiClient);

  protected readonly saving = injectDialogSave(this.surface, {
    notDone: 'Not turned on.',
    mayBe: 'Saving may be on.',
    done: () => this.data.saved(),
  });

  private readonly now = injectLocalNow();

  protected readonly today = computed(() => this.now().day);

  protected readonly latest = computed(() => addDays(this.today(), MOST_DAYS));

  private readonly firstDay = addDays(this.now().day, DEFAULT_DAYS);

  protected readonly size = signal(DEFAULT_MB);

  protected readonly day = signal<string | null>(this.firstDay);

  /** Once sent without an answer, closing loses nothing that was typed. */
  protected readonly unsaved = computed(() =>
    this.saving.unanswered() || (this.size() === DEFAULT_MB && this.day() === this.firstDay)
      ? null
      : 'Saving pictures isn’t turned on yet.',
  );

  protected readonly sizeMistake = computed(() => {
    const megabytes = Number(this.size().trim());
    const isAllowed = Number.isInteger(megabytes) && megabytes >= 10 && megabytes <= 2000;

    return isAllowed ? null : 'Use 10 MB to 2 GB.';
  });

  protected readonly dayMistake = computed(() => {
    const day = this.day();
    const isAllowed = day !== null && day >= this.today() && day <= this.latest();

    return isAllowed ? null : `Choose a day until ${formatDate(`${this.latest()}T12:00:00Z`)}.`;
  });

  protected async save(): Promise<void> {
    if (this.surface.saving() || this.sizeMistake() || this.dayMistake()) {
      return;
    }

    const body = { max_bytes: Number(this.size().trim()) * MB, last_day: this.day()! };

    await this.saving.send((idempotencyKey) =>
      this.api.post('/api/v1/ai/saved-prints', { body, idempotencyKey }),
    );
  }
}

export function openSavePicturesDialog(
  surfaces: SurfaceOpener,
  data: SavePicturesData,
  origin: HTMLElement,
): void {
  surfaces.open<SavePicturesDialog, SavePicturesData, true>(SavePicturesDialog, {
    kind: 'dialog',
    title: data.runningPrint ? 'Save pictures of this print?' : 'Save pictures of your next print?',
    origin,
    data,
  });
}
