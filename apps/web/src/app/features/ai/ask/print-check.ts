import { Component, computed, inject, input, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { map } from 'rxjs';

import { aiLinks } from '../../../core/ai/ai-links';
import { ApiClient, fillPath } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import {
  DISPLAY_TIME_ZONE,
  formatDateTime,
  formatTime,
  parseInstant,
} from '../../../core/format/instant';
import { CoverageBar } from '../../../shared/coverage/coverage-bar';
import { viewPictures } from '../../../shared/pictures/picture-viewer';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { Surfaces } from '../../../shared/ui/surface';
import { PrintCheck, printerReport, problemWords } from './print-check-words';

const PICTURE_TIME = new Intl.DateTimeFormat('en-GB', {
  timeZone: DISPLAY_TIME_ZONE,
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hourCycle: 'h23',
});

@Component({
  selector: 'app-print-check',
  imports: [CoverageBar, DemoMark, RouterLink],
  templateUrl: './print-check.html',
  host: { class: 'col g16' },
})
export class PrintCheckView {
  readonly check = input.required<PrintCheck>();
  readonly reopened = input(false);

  private readonly api = inject(ApiClient);
  private readonly surfaces = inject(Surfaces);

  protected readonly links = aiLinks;
  protected readonly report = computed(() => printerReport(this.check()));
  protected readonly problemWords = problemWords;
  protected readonly formatTime = formatTime;
  protected readonly failedPicture = signal<string | null>(null);
  protected readonly pictureTime = computed(() => {
    const takenAt = this.check().picture_taken_at;
    const instant = parseInstant(takenAt);

    if (instant === null) {
      return null;
    }

    return this.reopened() ? formatDateTime(takenAt) : PICTURE_TIME.format(instant);
  });

  // Picture data is never copied into the answer. Only display a retained frame matching
  // both the print and instant. The printer's current frame could be a different picture.
  protected readonly picture = createResource({
    params: () => {
      const check = this.check();
      return check.about?.kind === 'print' && check.picture_taken_at
        ? { attemptId: check.about.id, at: check.picture_taken_at }
        : undefined;
    },
    load: ({ attemptId, at }) =>
      this.api
        .get('/api/v1/ai/detection/samples', { query: { attempt_id: attemptId, limit: 24 } })
        .pipe(
          map(({ items }) =>
            items.find(
              (sample) =>
                sample.has_picture &&
                sample.attempt_id === attemptId &&
                parseInstant(sample.frame_at) === parseInstant(at),
            ),
          ),
          map((sample) =>
            sample
              ? {
                  id: sample.id,
                  url: fillPath('/api/v1/ai/detection/samples/{sample_id}/frame', {
                    sample_id: sample.id,
                  }),
                  takenAt: at,
                }
              : null,
          ),
        ),
  });

  protected view(event: MouseEvent): void {
    const picture = this.picture.data();

    if (picture) {
      void viewPictures(
        this.surfaces,
        { pictures: [picture], startAt: picture.id },
        event.currentTarget as HTMLElement,
      );
    }
  }
}
