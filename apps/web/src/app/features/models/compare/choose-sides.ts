import { Component, Signal, computed, input, output } from '@angular/core';

import { SelectField } from '../../../shared/ui/forms';
import { PickOption, SurfaceFrame, SurfaceOpener, injectSurface } from '../../../shared/ui/surface';
import type { RevisionChoice } from './compare-types';

export interface SideChosen {
  side: 'left' | 'right';
  revisionId: string;
}

/** The revisions one side can show. The one on the other side stays in the list, in grey (M24.9). */
export function revisionOptions(
  choices: readonly RevisionChoice[],
  otherId: string,
): PickOption<string>[] {
  return choices.map(({ revisionId, label, note, isNewest }) => ({
    value: revisionId,
    text: `Revision ${label}`,
    detail: [note, isNewest ? 'newest' : null].filter(Boolean).join(', ') || undefined,
    unavailable: revisionId === otherId ? 'Already on the other side' : undefined,
  }));
}

/** One of the two lists, "Left" or "Right" (board M22). */
@Component({
  selector: 'app-side-field',
  imports: [SelectField],
  host: { class: 'block' },
  template: `
    <app-select-field
      failedText="The revisions didn’t load"
      [label]="side() === 'left' ? 'Left' : 'Right'"
      [options]="options()"
      [value]="chosenId()"
      (valueChange)="choose($event)"
    />
  `,
})
export class SideField {
  readonly side = input.required<'left' | 'right'>();

  readonly choices = input.required<readonly RevisionChoice[]>();

  readonly chosenId = input.required<string>();

  readonly otherId = input.required<string>();

  readonly chosen = output<SideChosen>();

  protected readonly options = computed(() => revisionOptions(this.choices(), this.otherId()));

  protected choose(revisionId: string | null): void {
    if (revisionId !== null && revisionId !== this.chosenId()) {
      this.chosen.emit({ side: this.side(), revisionId });
    }
  }
}

export interface ChooseSidesData {
  /** Live, because a choice changes the page behind it at once. */
  left: Signal<{ choices: readonly RevisionChoice[]; chosenId: string }>;
  right: Signal<{ choices: readonly RevisionChoice[]; chosenId: string }>;
  choose: (chosen: SideChosen) => void;
}

@Component({
  selector: 'app-choose-sides',
  imports: [SideField, SurfaceFrame],
  template: `
    @let left = surface.data.left();
    @let right = surface.data.right();

    <app-surface-frame>
      <app-side-field
        side="left"
        [choices]="left.choices"
        [chosenId]="left.chosenId"
        [otherId]="right.chosenId"
        (chosen)="surface.data.choose($event)"
      />

      <app-side-field
        side="right"
        [choices]="right.choices"
        [chosenId]="right.chosenId"
        [otherId]="left.chosenId"
        (chosen)="surface.data.choose($event)"
      />
    </app-surface-frame>
  `,
})
class ChooseSides {
  protected readonly surface = injectSurface<ChooseSidesData>();
}

/** "Choose others" on a phone: both lists in one sheet (boards M25 and M26). */
export function openChooseSides(
  surfaces: SurfaceOpener,
  origin: HTMLElement,
  data: ChooseSidesData,
): void {
  surfaces.open<ChooseSides, ChooseSidesData>(ChooseSides, {
    kind: 'dialog',
    title: 'Choose others',
    origin,
    data,
  });
}
