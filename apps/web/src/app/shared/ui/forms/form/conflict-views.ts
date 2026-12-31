import {
  Component,
  ElementRef,
  afterNextRender,
  computed,
  inject,
  input,
  output,
  signal,
  viewChild,
} from '@angular/core';

import { Button } from '../../button/button';
import { Clipboard } from '../../feedback/clipboard';
import { Icon } from '../../icon/icon';
import { injectLocalNow } from '../fields/local-now';
import { changedAtText, changedText, notChosenText } from './conflict-text';
import { AnyEditForm } from './edit-form-types';
import { SaveProblem } from './form-messages';

/** Yours, the other device's and the old value of every field in question (P18). */
@Component({
  selector: 'app-conflict-values',
  host: { class: 'block' },
  template: `
    @if (form().question(); as question) {
      <div class="flex flex-col gap-4">
        @for (conflict of question.conflicts; track conflict.key) {
          <div class="flex flex-col gap-2">
            @if (question.conflicts.length > 1) {
              <span class="lab">{{ conflict.label }}</span>
            }

            <dl class="kv">
              <dt>Yours</dt>
              <dd class="wrap-anywhere">{{ conflict.mine }}</dd>

              <dt>Other device</dt>
              <dd class="wrap-anywhere">{{ conflict.theirs }}{{ timeText() }}</dd>

              @if (!inDialog()) {
                <dt>Before</dt>
                <dd class="wrap-anywhere">{{ conflict.before }}</dd>
              }
            </dl>
          </div>
        }
      </div>
    }
  `,
})
export class ConflictValues {
  readonly form = input.required<Pick<AnyEditForm, 'question'>>();

  /** The dialog says the time next to the value and leaves out the old one (P10.13). */
  readonly inDialog = input(false);

  private readonly now = injectLocalNow();

  protected readonly timeText = computed(() => {
    const changedAt = this.form().question()?.changedAt ?? null;
    const text = this.inDialog() ? changedAtText(changedAt, this.now().day) : '';

    return text && `,${text}`;
  });
}

/** Takes the place of the buttons in a drawer (P18). Show it while the form has a `question`. */
@Component({
  selector: 'app-conflict-choice',
  imports: [Button, SaveProblem],
  host: { class: 'flex w-full flex-wrap gap-3' },
  template: `
    @if (form().question(); as question) {
      <app-save-problem class="w-full empty:hidden" [form]="form()" [what]="what()" />

      <div class="flex w-full flex-col gap-1">
        <p #title class="b" tabindex="-1">{{ titleText() }}</p>

        @if (!form().noAnswer()) {
          <p class="s m">Nothing is saved yet. {{ notChosen() }}</p>
        }
      </div>

      <button
        appButton
        class="grow"
        kind="primary"
        [saving]="form().saving() && chosen() === 'mine'"
        [unavailable]="isBusy() && chosen() !== 'mine'"
        (click)="choose('mine')"
      >
        Use mine
      </button>

      <button
        appButton
        class="grow"
        [saving]="form().saving() && chosen() === 'other'"
        [unavailable]="isBusy() && chosen() !== 'other'"
        (click)="choose('other')"
      >
        Use the other
      </button>
    }
  `,
})
export class ConflictChoice {
  readonly form = input.required<AnyEditForm>();

  /** "The model", for when saving fails. */
  readonly what = input.required<string>();

  protected readonly chosen = signal<'mine' | 'other' | null>(null);

  /** Without an answer only the same choice can be sent again. */
  protected readonly isBusy = computed(() => this.form().saving() || this.form().noAnswer());

  private readonly now = injectLocalNow();

  private readonly title = viewChild<ElementRef<HTMLElement>>('title');

  protected readonly titleText = computed(() => {
    const question = this.form().question();

    return question
      ? changedText(question.conflicts) +
          ` on another device${changedAtText(question.changedAt, this.now().day)}`
      : '';
  });

  protected readonly notChosen = computed(() =>
    notChosenText(this.form().question()?.conflicts ?? []),
  );

  constructor() {
    // The Save button that had the focus is gone. Not to "Use mine": a second Enter would choose.
    afterNextRender(() => this.title()?.nativeElement.focus({ preventScroll: true }));
  }

  protected choose(choice: 'mine' | 'other'): void {
    this.chosen.set(choice);
    void (choice === 'mine' ? this.form().useMine() : this.form().useOther());
  }
}

/** While editing: the fields stay as they are and this says what is new (P10.12). */
@Component({
  selector: 'app-changed-elsewhere-note',
  imports: [Button, Icon],
  host: { role: 'status' },
  template: `
    @if (form().changedElsewhere(); as change) {
      <div class="note warn">
        <app-icon name="info" />

        <div class="grow">
          <p class="b">{{ titleText() }}</p>
          <p class="s wrap-anywhere">On another device, to {{ values() }}.</p>
        </div>

        <button
          appButton
          small
          aria-label="Show what changed"
          (click)="form().showChangedElsewhere()"
        >
          Show
        </button>
      </div>
    }
  `,
})
export class ChangedElsewhereNote {
  readonly form = input.required<Pick<AnyEditForm, 'changedElsewhere' | 'showChangedElsewhere'>>();

  private readonly now = injectLocalNow();

  protected readonly titleText = computed(() => {
    const change = this.form().changedElsewhere();

    return change
      ? changedText(change.conflicts) + changedAtText(change.changedAt, this.now().day)
      : '';
  });

  protected readonly values = computed(() =>
    (this.form().changedElsewhere()?.conflicts ?? [])
      .map(({ theirs }) => `“${theirs}”`)
      .join(' and '),
  );
}

/** The record is gone: the text can still be copied (P10.14). */
@Component({
  selector: 'app-record-gone',
  imports: [Button, Icon],
  template: `
    <div class="flex flex-col gap-3">
      <div class="note bad" role="alert">
        <app-icon name="warn" />

        <div class="grow">
          <p class="b">{{ title() }}</p>
          <p class="s">Your change can’t be saved.</p>
        </div>
      </div>

      @if (copyFailed()) {
        <p class="s">Couldn’t copy. Select the text and copy it yourself.</p>
        <p class="s wrap-anywhere whitespace-pre-line select-text">{{ typedText() }}</p>
      }

      <div class="flex flex-wrap items-center gap-3">
        <button appButton (click)="copy()">Copy my text</button>
        <button appButton kind="primary" (click)="closed.emit()">Close</button>
        <span class="s m" role="status">{{ copied() ? 'Copied' : '' }}</span>
      </div>
    </div>
  `,
})
export class RecordGone {
  /** "This tag was removed on another device" */
  readonly title = input.required<string>();

  /** `typedText()` of the form. */
  readonly typedText = input.required<string>();

  readonly closed = output<void>();

  private readonly clipboard = inject(Clipboard);

  protected readonly copied = signal(false);

  protected readonly copyFailed = signal(false);

  protected async copy(): Promise<void> {
    const isCopied = await this.clipboard.write(this.typedText());

    this.copied.set(isCopied);
    this.copyFailed.set(!isCopied);
  }
}
