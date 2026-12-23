import { Component, computed, signal } from '@angular/core';

import { FilamentDot } from '../../shared/ui/filament/filament-dot';
import {
  PickList,
  PickListState,
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  SurfaceProblem,
  createSurfaceStep,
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

      <button surfaceOther type="button" class="btn quiet sm" (click)="chosen.set([])">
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

      <div class="row sp min-h-11">
        <span class="b">Proven fit only</span>

        <button
          type="button"
          class="switch"
          role="switch"
          aria-label="Proven fit only"
          [attr.aria-checked]="isProven()"
          (click)="isProven.set(!isProven())"
        ></button>
      </div>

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

export interface WeighData {
  /** What the first try to save does. */
  saving: 'works' | 'fails' | 'has failed';
  start: string;
}

/** P3.1 to P3.3: a form in a drawer. */
@Component({
  selector: 'app-weigh-demo',
  imports: [SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame [problem]="problem()" [unsaved]="unsaved()">
      <div class="field">
        <label [attr.for]="id">Weight on the scale</label>

        <div class="input gap-2">
          <input inputmode="decimal" [id]="id" [value]="typed()" (input)="type($event)" />
          <span class="m">g</span>
        </div>

        <span class="s m">Spool and filament together</span>
      </div>

      <button surfaceMain type="button" class="btn pri" (click)="save()">Save weight</button>
      <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">
        Cancel
      </button>
    </app-surface-frame>
  `,
})
export class WeighDemo {
  private static count = 0;

  protected readonly surface = injectSurface<WeighData, string>();

  protected readonly id = `weigh-demo-${(WeighDemo.count += 1)}`;

  protected readonly typed = signal('356');

  protected readonly unsaved = computed(() =>
    this.typed() === this.surface.data.start ? null : 'You haven’t saved this weight.',
  );

  protected readonly problem = signal<SurfaceProblem | null>(
    this.surface.data.saving === 'has failed' ? NOT_SAVED : null,
  );

  private tries = 0;

  protected type(event: Event): void {
    this.typed.set((event.target as HTMLInputElement).value);
  }

  protected save(): void {
    this.tries += 1;
    this.problem.set(null);

    if (this.surface.data.saving === 'fails' && this.tries === 1) {
      this.surface.setSaving(true);

      setTimeout(() => {
        this.surface.setSaving(false);
        this.problem.set(NOT_SAVED);
      }, 1_000);
      return;
    }

    this.surface.close(this.typed());
  }
}

const NOT_SAVED: SurfaceProblem = {
  title: 'No answer. It may have worked.',
  text: 'Filamentry looks it up as soon as the server answers.',
  tone: 'no-answer',
};

/** P3.4: a short form in a dialog. */
@Component({
  selector: 'app-collection-demo',
  imports: [SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      <div class="field">
        <label [attr.for]="id">Name</label>

        <div class="input">
          <input value="Garden" [id]="id" />
        </div>
      </div>

      <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">
        Cancel
      </button>

      <button surfaceMain type="button" class="btn pri" (click)="surface.close()">
        Create collection
      </button>
    </app-surface-frame>
  `,
})
export class CollectionDemo {
  private static count = 0;

  protected readonly surface = injectSurface();

  protected readonly id = `collection-demo-${(CollectionDemo.count += 1)}`;
}

/** A step inside a dialog: the ticks are kept while the name is typed. */
@Component({
  selector: 'app-collection-step-demo',
  imports: [SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      <div class="col g8" [hidden]="step.isOpen()">
        @for (name of names(); track name) {
          <label class="check">
            <input type="checkbox" />
            {{ name }}
          </label>
        }

        <button type="button" class="btn sm self-start" (click)="step.open()">
          New collection
        </button>
      </div>

      @if (step.isOpen()) {
        <div class="field">
          <label [attr.for]="id">Name</label>

          <div class="input">
            <input data-surface-step-focus [id]="id" [value]="typed()" (input)="type($event)" />
          </div>
        </div>
      }

      @if (step.isOpen()) {
        <button surfaceOther type="button" class="btn" (click)="step.back()">Cancel</button>
      }

      @if (step.isOpen()) {
        <button surfaceMain type="button" class="btn pri" (click)="create()">Create</button>
      } @else {
        <button surfaceMain type="button" class="btn pri" (click)="surface.close()">Add</button>
      }
    </app-surface-frame>
  `,
})
export class CollectionStepDemo {
  protected readonly surface = injectSurface();

  protected readonly names = signal(['Desk', 'Workshop']);

  protected readonly typed = signal('');

  protected readonly id = 'collection-step-demo-name';

  protected readonly step = createSurfaceStep({
    title: 'New collection',
    sentence: () => (this.typed().trim() ? 'The new collection isn’t saved.' : null),
    discard: () => this.typed.set(''),
  });

  protected type(event: Event): void {
    this.typed.set((event.target as HTMLInputElement).value);
  }

  protected create(): void {
    const name = this.typed().trim();

    if (name) {
      this.names.update((all) => [...all, name]);
    }

    this.step.done();
  }
}
