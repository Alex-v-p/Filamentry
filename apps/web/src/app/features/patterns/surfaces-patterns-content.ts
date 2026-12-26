import { Component, computed, signal } from '@angular/core';

import { FilamentDot } from '../../shared/ui/filament/filament-dot';
import {
  PickList,
  PickListState,
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  injectSurface,
} from '../../shared/ui/surface';

export interface Choice {
  text: string;
  hint?: string;
  colour?: string;
}

export interface ChoicesData {
  choices: readonly Choice[];
  chosen: string;
  /** "Show 6 models" */
  show: string;
}

/** P2.4: a popover with choices. */
@Component({
  selector: 'app-choices-demo',
  imports: [FilamentDot, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      <div class="col">
        @for (choice of surface.data.choices; track choice.text) {
          <label class="check">
            <input
              type="checkbox"
              [checked]="chosen().includes(choice.text)"
              (change)="toggle(choice.text)"
            />

            <span class="row g8">
              @if (choice.colour) {
                <app-filament-dot [colour]="choice.colour" />
              }

              <span>
                {{ choice.text }}

                @if (choice.hint) {
                  <span class="s m block font-normal">{{ choice.hint }}</span>
                }
              </span>
            </span>
          </label>
        }
      </div>

      <!-- On a sheet "Clear" has a border (P4), in a popover it is quiet. -->
      <button
        surfaceOther
        type="button"
        class="btn sm"
        [class.quiet]="surface.form() !== 'sheet'"
        (click)="chosen.set([])"
      >
        Clear
      </button>

      <button surfaceMain type="button" class="btn pri sm" (click)="surface.close(chosen())">
        {{ surface.data.show }}
      </button>
    </app-surface-frame>
  `,
})
export class ChoicesDemo {
  protected readonly surface = injectSurface<ChoicesData, readonly string[]>();

  protected readonly chosen = signal<readonly string[]>([this.surface.data.chosen]);

  protected toggle(text: string): void {
    this.chosen.update((chosen) =>
      chosen.includes(text) ? chosen.filter((other) => other !== text) : [...chosen, text],
    );
  }
}

/** P2.5: a popover about one thing. */
@Component({
  selector: 'app-suggestion-demo',
  imports: [SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame mainFirst>
      <p class="s m">Why: the file has two separate shapes that mirror each other.</p>

      <button surfaceMain type="button" class="btn pri sm" (click)="surface.close()">Accept</button>
      <button surfaceOther type="button" class="btn sm" (click)="surface.close()">Change</button>
      <button surfaceOther type="button" class="btn quiet sm" (click)="surface.close()">
        Reject
      </button>
    </app-surface-frame>
  `,
})
export class SuggestionDemo {
  protected readonly surface = injectSurface();
}

/** P4: the filters of the library as a sheet, with a list that takes several choices. */
@Component({
  selector: 'app-filters-demo',
  imports: [FilamentDot, PickList, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame titleFirst>
      <div>
        <p class="lab">Material</p>

        <app-pick-list
          multiple
          class="-mx-3"
          title="Material"
          [state]="materials"
          [chosen]="chosen()"
          (picked)="toggle($event)"
        />
      </div>

      <div class="col g8">
        <p class="lab">Colour</p>

        <div class="row g8 wrap">
          @for (colour of colours; track colour.text) {
            <button
              type="button"
              class="chip"
              [attr.aria-pressed]="colour.text === pressed()"
              (click)="pressed.set(colour.text)"
            >
              <app-filament-dot [colour]="colour.colour" />
              {{ colour.text }}
            </button>
          }
        </div>
      </div>

      <label class="row sp min-h-11">
        <span class="b">Proven fit only</span>

        <button
          type="button"
          class="switch"
          role="switch"
          aria-label="Proven fit only"
          [attr.aria-checked]="isProven()"
          (click)="isProven.set(!isProven())"
        ></button>
      </label>

      <button surfaceOther type="button" class="btn" (click)="chosen.set([])">Clear</button>
      <button surfaceMain type="button" class="btn pri" (click)="surface.close()">
        Show 3 models
      </button>
    </app-surface-frame>
  `,
})
export class FiltersDemo {
  protected readonly surface = injectSurface();

  protected readonly materials: PickListState<string> = {
    status: 'ready',
    options: [
      { value: 'PETG', text: 'PETG' },
      { value: 'PLA', text: 'PLA' },
    ],
  };

  protected readonly colours = [
    { text: 'Black', colour: '#2A2D2B' },
    { text: 'White', colour: '#F7F7F4' },
    { text: 'Orange', colour: '#E0682A' },
  ];

  protected readonly chosen = signal<readonly string[]>(['PETG']);

  protected readonly pressed = signal('Black');

  protected readonly isProven = signal(false);

  protected toggle(value: string): void {
    this.chosen.update((chosen) =>
      chosen.includes(value) ? chosen.filter((other) => other !== value) : [...chosen, value],
    );
  }
}
