/** The drawers and dialogs of the surfaces page that hold typed values. */
import { Component, computed, signal } from '@angular/core';

import { Button } from '../../shared/ui/button/button';
import {
  ExtraChoice,
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  SurfaceProblem,
  createSurfaceStep,
  injectSurface,
} from '../../shared/ui/surface';

const ANSWER_AFTER_MS = 1_000;

export interface WeighData {
  /** What the first try to save does. */
  saving: 'works' | 'gets no answer' | 'got no answer';
  start: string;
}

const NO_ANSWER: SurfaceProblem = {
  title: 'No answer. It may have worked.',
  text: 'Filamentry looks it up as soon as the server answers. Trying again can’t save it twice.',
  tone: 'no-answer',
};

/** P3.1, P3.2 and P3.7: a form in a drawer. */
@Component({
  selector: 'app-weigh-demo',
  imports: [Button, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame [problem]="problem()" [unsaved]="unsaved()">
      <div class="field">
        <label [attr.for]="id">Weight on the scale</label>

        <div class="input gap-2">
          <input
            inputmode="decimal"
            [id]="id"
            [value]="typed()"
            [readOnly]="isLocked()"
            (input)="type($event)"
          />
          <span class="m">g</span>
        </div>

        <span class="s m">Spool and filament together</span>
      </div>

      <button surfaceMain appButton kind="primary" [saving]="isSaving()" (click)="save()">
        Save weight
      </button>

      <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">
        {{ hasNoAnswer() ? 'Close' : 'Cancel' }}
      </button>
    </app-surface-frame>
  `,
})
export class WeighDemo {
  private static count = 0;

  protected readonly surface = injectSurface<WeighData, string>();

  protected readonly id = `weigh-demo-${(WeighDemo.count += 1)}`;

  protected readonly typed = signal('356');

  protected readonly problem = signal<SurfaceProblem | null>(
    this.surface.data.saving === 'got no answer' ? NO_ANSWER : null,
  );

  protected readonly isSaving = signal(false);

  protected readonly hasNoAnswer = computed(() => this.problem() === NO_ANSWER);

  protected readonly isLocked = computed(() => this.isSaving() || this.hasNoAnswer());

  /** Without an answer the value is kept, so closing asks nothing. */
  protected readonly unsaved = computed(() =>
    this.typed() === this.surface.data.start || this.hasNoAnswer()
      ? null
      : 'You haven’t saved this weight.',
  );

  private tries = 0;

  protected type(event: Event): void {
    this.typed.set((event.target as HTMLInputElement).value);
  }

  protected save(): void {
    this.tries += 1;

    if (this.surface.data.saving !== 'gets no answer' || this.tries > 1) {
      this.surface.close(this.typed());
      return;
    }

    this.isSaving.set(true);
    this.surface.setSaving(true);

    setTimeout(() => {
      this.isSaving.set(false);
      this.surface.setSaving(false);
      this.problem.set(NO_ANSWER);
    }, ANSWER_AFTER_MS);
  }
}

/** M70: the question has a third button, and here what it does fails. */
@Component({
  selector: 'app-estimate-demo',
  imports: [SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame [problem]="problem()" [unsaved]="unsaved()" [extraChoice]="saveFigures">
      <div class="field">
        <label for="estimate-demo-grams">Filament for this plate</label>

        <div class="input gap-2">
          <input
            id="estimate-demo-grams"
            inputmode="decimal"
            [value]="typed()"
            (input)="type($event)"
          />
          <span class="m">g</span>
        </div>
      </div>

      <button surfaceMain type="button" class="btn pri" (click)="surface.close()">
        Save estimate
      </button>

      <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">
        Cancel
      </button>
    </app-surface-frame>
  `,
})
export class EstimateDemo {
  protected readonly surface = injectSurface();

  protected readonly typed = signal('');

  protected readonly problem = signal<SurfaceProblem | null>(null);

  protected readonly unsaved = computed(() =>
    this.typed().trim() ? 'You typed figures for this plate.' : null,
  );

  protected readonly saveFigures: ExtraChoice = {
    label: 'Save figures',
    run: () =>
      new Promise((resolve) => {
        setTimeout(() => {
          this.problem.set({
            title: 'The figures aren’t saved',
            text: 'The server’s disk is full.',
          });
          resolve(false);
        }, ANSWER_AFTER_MS);
      }),
  };

  protected type(event: Event): void {
    this.typed.set((event.target as HTMLInputElement).value);
    this.problem.set(null);
  }
}

export interface CollectionData {
  /** What stands in the field when it opens. */
  name: string;
}

/** P3.4: a short form in a dialog. */
@Component({
  selector: 'app-collection-demo',
  imports: [SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame [unsaved]="unsaved()">
      <div class="field">
        <label [attr.for]="id">Name</label>

        <div class="input">
          <input [id]="id" [value]="typed()" (input)="type($event)" />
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

  protected readonly surface = injectSurface<CollectionData>();

  protected readonly id = `collection-demo-${(CollectionDemo.count += 1)}`;

  protected readonly typed = signal(this.surface.data.name);

  protected readonly unsaved = computed(() =>
    this.typed() === this.surface.data.name ? null : 'The new collection isn’t saved.',
  );

  protected type(event: Event): void {
    this.typed.set((event.target as HTMLInputElement).value);
  }
}

/** A step inside a dialog: the ticks are kept while the name is typed. */
@Component({
  selector: 'app-collection-step-demo',
  imports: [SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame [unsaved]="unsaved()">
      <div class="col g8" [hidden]="step.isOpen()">
        @for (name of names(); track name) {
          <label class="check">
            <input type="checkbox" [checked]="ticked().has(name)" (change)="toggle(name)" />
            {{ name }}
          </label>
        }

        <button
          #newCollection
          type="button"
          class="btn sm self-start"
          (click)="step.open(newCollection)"
        >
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
      } @else {
        <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">
          Cancel
        </button>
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

  protected readonly ticked = signal<ReadonlySet<string>>(new Set());

  protected readonly typed = signal('');

  protected readonly id = 'collection-step-demo-name';

  protected readonly unsaved = computed(() =>
    this.ticked().size ? 'Your choice of collections isn’t saved.' : null,
  );

  protected readonly step = createSurfaceStep({
    title: 'New collection',
    sentence: () => (this.typed().trim() ? 'The new collection isn’t saved.' : null),
    discard: () => this.typed.set(''),
  });

  protected type(event: Event): void {
    this.typed.set((event.target as HTMLInputElement).value);
  }

  protected toggle(name: string): void {
    this.ticked.update((ticked) => {
      const next = new Set(ticked);

      if (!next.delete(name)) {
        next.add(name);
      }

      return next;
    });
  }

  protected create(): void {
    const name = this.typed().trim();

    if (name) {
      this.names.update((all) => [...all, name]);
      this.toggle(name);
    }

    this.step.done();
  }
}
