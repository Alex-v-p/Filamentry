/** Who, About or Result: tick boxes that apply at once (boards F11.4 to F11.6). */
import { Component, Signal, computed } from '@angular/core';

import { CheckboxField } from '../../../shared/ui/forms/fields/checkbox-field';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOpener,
  SurfaceOther,
  injectSurface,
} from '../../../shared/ui/surface';

export interface ChoiceData {
  title: string;

  choices: readonly { value: string; name: string }[];

  chosen: Signal<readonly string[]>;

  /** The number behind a choice, for "Who". */
  counts?: Signal<Record<string, number> | null>;

  apply: (chosen: string[]) => void;
}

@Component({
  selector: 'app-choice-popover',
  imports: [CheckboxField, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      <fieldset class="col g8">
        <legend class="sr">{{ data.title }}</legend>

        @for (row of rows(); track row.value) {
          <app-checkbox-field
            [label]="row.label"
            [checked]="data.chosen().includes(row.value)"
            (checkedChange)="tick(row.value, $event)"
          />
        }
      </fieldset>

      <button surfaceOther type="button" class="btn quiet" (click)="data.apply([])">Clear</button>

      <button surfaceMain type="button" class="btn" (click)="surface.close()">Done</button>
    </app-surface-frame>
  `,
})
export class ChoicePopover {
  protected readonly surface = injectSurface<ChoiceData>();

  protected readonly data = this.surface.data;

  protected readonly rows = computed(() => {
    const counts = this.data.counts?.();

    return this.data.choices.map(({ value, name }) => ({
      value,
      label: counts ? `${name} ${counts[value] ?? 0}` : name,
    }));
  });

  protected tick(value: string, isTicked: boolean): void {
    const others = this.data.chosen().filter((one) => one !== value);

    this.data.apply(isTicked ? [...others, value] : others);
  }
}

export function openChoices(surfaces: SurfaceOpener, origin: HTMLElement, data: ChoiceData): void {
  surfaces.open<ChoicePopover, ChoiceData>(ChoicePopover, {
    kind: 'popover',
    title: data.title,
    origin,
    data,
  });
}
