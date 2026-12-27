import { Component, computed, inject, input } from '@angular/core';
import { Router } from '@angular/router';

import { DemoState } from '../../../core/demo/demo-state';
import { Note } from '../../../shared/ui/feedback/note';
import { Surfaces } from '../../../shared/ui/surface';
import { filamentLinks } from '../data/filament-links';
import { SampleClock } from '../data/sample-clock';
import { openEmptyWeightDialog } from '../forms/empty-weight-dialog';
import type { HistoryLine } from './history-words';
import { NoteAction, noteOfSpool } from './note-of-spool';
import type { SpoolData } from './spool-words';

const BUTTON_TEXT: Record<NoteAction['kind'], string> = {
  weigh: 'Weigh',
  empty_weight: 'Confirm or change',
  confirm: 'Confirm the print',
  new_plan: 'Make a new plan',
};

@Component({
  selector: 'app-spool-note',
  imports: [Note],
  host: { class: 'block empty:hidden' },
  template: `
    @if (note(); as note) {
      <app-note [kind]="note.kind" [heading]="note.title" [body]="note.text">
        @if (note.action; as action) {
          <button noteAction type="button" class="btn sm" (click)="run(action, $event)">
            {{ buttonText[action.kind] }}
          </button>
        }
      </app-note>
    }
  `,
})
export class SpoolNote {
  private readonly sampleClock = inject(SampleClock);

  private readonly demoState = inject(DemoState);

  private readonly router = inject(Router);

  private readonly surfaces = inject(Surfaces);

  readonly data = input.required<SpoolData>();

  /** The newest history lines, which name the print of an uncounted weighing. */
  readonly history = input<readonly HistoryLine[]>([]);

  protected readonly buttonText = BUTTON_TEXT;

  protected readonly note = computed(() => {
    const { page } = this.data();

    if (page.retired_at) {
      return null;
    }

    const fullDates = page.spool.is_demo && this.demoState.usesFullDates();
    const measuredAt = page.last_weighing?.measured_at;

    return noteOfSpool(
      this.data(),
      this.sampleClock.nowFor(page.spool.is_demo, measuredAt),
      fullDates,
      this.history(),
    );
  });

  protected run(action: NoteAction, event: Event): void {
    const spoolId = this.data().spool.id;

    if (action.kind === 'empty_weight') {
      const origin = event.currentTarget as HTMLElement;

      openEmptyWeightDialog(this.surfaces, { spoolId, origin });
    } else if (action.kind === 'new_plan') {
      void this.router.navigateByUrl(filamentLinks.newPlan);
    } else if (action.kind === 'confirm') {
      void this.router.navigateByUrl(filamentLinks.confirmPrint(action.attemptId));
    } else {
      const link = filamentLinks.weigh(spoolId);

      void this.router.navigate([link.path], { queryParams: link.query });
    }
  }
}
