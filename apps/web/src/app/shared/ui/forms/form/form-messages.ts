import { Component, ElementRef, computed, effect, inject, input, viewChild } from '@angular/core';

import { LocalTimePipe } from '../../../../core/format/pipes';
import { Icon } from '../../icon/icon';
import { EditFormDirective } from './edit-form-directive';
import { AnyEditForm, FormMistake } from './edit-form-types';
import { ALREADY_ADDED } from './save-run';

/** The list on top of a long form with mistakes (P7.5). Put it first inside the form. */
@Component({
  selector: 'app-mistake-list',
  imports: [Icon],
  host: { class: 'block' },
  template: `
    <div #note class="note bad" tabindex="-1" role="alert">
      <app-icon class="mt-0.5 text-bad" name="warn" />

      <div>
        <p class="b">{{ title() }}</p>

        <ul class="s mt-1 flex flex-col gap-1">
          @for (mistake of mistakes(); track mistake.text) {
            <li>
              <button
                type="button"
                class="link min-h-6 text-left max-md:min-h-11"
                (click)="mistake.focus()"
              >
                {{ mistake.text }}
              </button>
            </li>
          }
        </ul>
      </div>
    </div>
  `,
})
export class MistakeList {
  readonly mistakes = input.required<readonly FormMistake[]>();

  readonly note = viewChild.required<ElementRef<HTMLElement>>('note');

  protected readonly title = computed(() => {
    const count = this.mistakes().length;

    return count === 1 ? '1 thing needs your attention' : `${count} things need your attention`;
  });
}

/** Shows the list when the last save of a long form found mistakes, until they are all fixed. */
@Component({
  selector: 'app-mistake-summary',
  imports: [MistakeList],
  template: `
    @if (directive.needsSummary() && directive.form().mistakes().length > 0) {
      <app-mistake-list [mistakes]="directive.form().mistakes()" />
    }
  `,
})
export class MistakeSummary {
  protected readonly directive = inject(EditFormDirective);

  private readonly list = viewChild(MistakeList);

  constructor() {
    effect(() => this.directive.registerSummary(this.list()?.note().nativeElement ?? null));
  }
}

/** Above the buttons when a save failed: what happened and that nothing is lost (P7.9). */
@Component({
  selector: 'app-save-problem',
  imports: [Icon],
  host: { role: 'alert' },
  template: `
    @if (form().problem(); as problem) {
      <div class="note bad">
        <app-icon class="mt-0.5 text-bad" name="warn" />

        <div class="grow">
          <p class="b">{{ what() }} {{ wasAdded() ? 'was already added' : 'isn’t saved' }}</p>

          <p class="s">
            {{ problem.isConnectionProblem ? 'Filamentry didn’t answer.' : problem.detail }}
            What you typed is still here.
          </p>
        </div>
      </div>
    }
  `,
})
export class SaveProblem {
  readonly form = input.required<Pick<AnyEditForm, 'problem'>>();

  /** "The spool" */
  readonly what = input.required<string>();

  protected readonly wasAdded = computed(() => this.form().problem()?.code === ALREADY_ADDED);
}

/** Next to the button: "Saved at 18:16" on pages that stay open, or that it takes long (P7.8). */
@Component({
  selector: 'app-save-status',
  imports: [Icon, LocalTimePipe],
  host: { role: 'status' },
  template: `
    @if (form().slow()) {
      <span class="s m">This is taking longer than usual.</span>
    } @else if (form().savedAt()) {
      <span class="st ok">
        <app-icon name="check" />
        Saved at {{ form().savedAt() | localTime }}
      </span>
    }
  `,
})
export class SaveStatusText {
  readonly form = input.required<Pick<AnyEditForm, 'slow' | 'savedAt'>>();
}
