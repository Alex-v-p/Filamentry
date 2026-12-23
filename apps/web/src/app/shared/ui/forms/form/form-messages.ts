import {
  Component,
  ElementRef,
  booleanAttribute,
  computed,
  effect,
  inject,
  input,
  viewChild,
} from '@angular/core';

import { LocalTimePipe } from '../../../../core/format/pipes';
import {
  ALREADY_SAVED,
  CHANGED_ONCE,
  KEEPS_CHANGING,
  NEVER_ARRIVED,
  STILL_HERE,
  TRY_AGAIN_STILL_HERE,
  hasKnownReason,
} from '../../../../core/saves/save-rules';
import { TechnicalDetails, TechnicalFacts, technicalFacts } from '../../feedback/technical-details';
import { Icon } from '../../icon/icon';
import { EditFormDirective } from './edit-form-directive';
import { AnyEditForm, FormMistake } from './edit-form-types';

/** The list on top of a long form with mistakes (P7.5). Put it first inside the form. */
@Component({
  selector: 'app-mistake-list',
  imports: [Icon],
  host: { class: 'block' },
  template: `
    <div #note class="note bad" tabindex="-1" role="alert">
      <app-icon name="warn" />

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

/**
 * Above the buttons when a save didn't end well: the server said no, with why (P7.9, P7.15), or
 * nobody knows yet (P7.13). Give Cancel the name "Close" while `form.noAnswer()` is true.
 */
@Component({
  selector: 'app-save-problem',
  imports: [Icon, TechnicalDetails],
  host: { role: 'alert' },
  template: `
    @if (form().noAnswer()) {
      <div class="note warn">
        <app-icon name="nolink" />

        <div class="grow">
          <p class="b">No answer. It may have worked.</p>

          <p class="s">
            Filamentry looks it up as soon as the server answers. Trying again can’t
            {{ adds() ? 'add' : 'save' }} it twice.
          </p>
        </div>
      </div>
    } @else if (form().problem(); as problem) {
      <div class="note bad">
        <app-icon name="warn" />

        <div class="grow">
          <p class="b">{{ titleText() }}</p>
          <p class="s">{{ whyText() }}</p>

          @if (facts(); as facts) {
            <details class="s mt-2">
              <summary class="link w-fit cursor-pointer">Technical details</summary>
              <app-technical-details class="mt-2" [facts]="facts" />
            </details>
          }
        </div>
      </div>
    }
  `,
})
export class SaveProblem {
  readonly form = input.required<Pick<AnyEditForm, 'problem' | 'noAnswer' | 'fillInAgain'>>();

  /** "The spool" */
  readonly what = input.required<string>();

  /** The form adds something new: "Trying again can’t add it twice." */
  readonly adds = input(false, { transform: booleanAttribute });

  protected readonly titleText = computed(() => {
    if (this.form().problem()?.code !== ALREADY_SAVED) {
      return `${this.what()} isn’t saved`;
    }

    return `${this.what()} was already ${this.adds() ? 'added' : 'saved'}`;
  });

  protected readonly whyText = computed(() => {
    const problem = this.form().problem();
    const fillInAgain = this.form().fillInAgain?.() ?? null;
    const whatStays = fillInAgain && `${fillInAgain}, the rest is still here.`;

    switch (problem?.code) {
      case NEVER_ARRIVED:
        return `Something went wrong. ${whatStays ?? TRY_AGAIN_STILL_HERE}`;
      case CHANGED_ONCE:
      case KEEPS_CHANGING:
        return problem.detail.replace(TRY_AGAIN_STILL_HERE, whatStays ?? TRY_AGAIN_STILL_HERE);
      default:
        return `${problem?.detail} ${whatStays ?? STILL_HERE}`;
    }
  });

  /** Only without a known reason: the message then says nothing the owner can act on. */
  protected readonly facts = computed<TechnicalFacts | null>(() => {
    const problem = this.form().problem();

    return problem && !hasKnownReason(problem)
      ? technicalFacts(problem, `Saving: ${this.what()}`, Date.now())
      : null;
  });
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
