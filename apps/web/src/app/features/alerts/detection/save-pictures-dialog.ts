/** "Save pictures of your next print?": the size and the day (C44.2, C44.16). */
import { Component, computed, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { RequestKey } from '../../../core/api/idempotency';
import { ApiProblem } from '../../../core/api/problem';
import { formatDate } from '../../../core/format/instant';
import { DateField, TextField, injectLocalNow } from '../../../shared/ui/forms';
import { addDays } from '../../../shared/ui/forms/values/local-time';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOpener,
  SurfaceOther,
  SurfaceProblem,
  injectSurface,
} from '../../../shared/ui/surface';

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
    <app-surface-frame [problem]="problem()" [unsaved]="unsaved()">
      <div class="col g16">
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
        Cancel
      </button>

      <button
        surfaceMain
        type="button"
        class="btn pri"
        [attr.aria-busy]="surface.saving() || null"
        [attr.aria-disabled]="sizeMistake() || dayMistake() ? true : null"
        (click)="save()"
      >
        Save its pictures
      </button>
    </app-surface-frame>
  `,
})
class SavePicturesDialog {
  protected readonly surface = injectSurface<SavePicturesData, true>();

  protected readonly data = this.surface.data;

  private readonly api = inject(ApiClient);

  private readonly key = new RequestKey();

  private readonly now = injectLocalNow();

  protected readonly today = computed(() => this.now().day);

  protected readonly latest = computed(() => addDays(this.today(), MOST_DAYS));

  private readonly firstDay = addDays(this.now().day, DEFAULT_DAYS);

  protected readonly size = signal(DEFAULT_MB);

  protected readonly day = signal<string | null>(this.firstDay);

  protected readonly problem = signal<SurfaceProblem | null>(null);

  protected readonly unsaved = computed(() =>
    this.size() === DEFAULT_MB && this.day() === this.firstDay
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

    this.surface.setSaving(true);
    this.problem.set(null);

    try {
      await firstValueFrom(
        this.api.post('/api/v1/ai/saved-prints', {
          body,
          idempotencyKey: this.key.keyFor(body),
        }),
      );
    } catch (error) {
      const problem = ApiProblem.from(error);

      if (!problem.isConnectionProblem) {
        this.key.reset();
      }

      this.problem.set(
        problem.isConnectionProblem
          ? {
              title: 'No answer. It may have worked.',
              text: 'Saving may be on.',
              tone: 'no-answer',
            }
          : { title: 'Not turned on.', text: problem.detail },
      );

      return;
    } finally {
      this.surface.setSaving(false);
    }

    this.data.saved();
    this.surface.close(true);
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
