import {
  Component,
  ElementRef,
  booleanAttribute,
  computed,
  input,
  model,
  viewChild,
} from '@angular/core';
import { FormCheckboxControl } from '@angular/forms/signals';

import { ApiProblem } from '../../../../core/api/problem';
import { Icon } from '../../icon/icon';
import { FieldBase } from './field-base';
import { ErrorText } from './field-frame';

/**
 * On or off (P1, P7.11). On a phone the switch can be tapped in 44 px, without looking bigger. With
 * `saveStatus` it is a switch that saves at once: see `createImmediateSave`.
 */
@Component({
  selector: 'app-switch-field',
  imports: [ErrorText, Icon],
  host: { class: 'block' },
  template: `
    <div class="flex items-center justify-between gap-3">
      <label class="b" [class.sr]="hideLabel()" [id]="id + '-label'" [attr.for]="id">
        {{ label() }}
      </label>

      <span class="s flex items-center gap-2" [class.flex-row-reverse]="hideLabel()">
        <span role="status">{{ statusText() }}</span>

        <button
          #control
          type="button"
          class="switch max-md:before:absolute max-md:before:-inset-x-px max-md:before:-inset-y-2.5"
          role="switch"
          [id]="id"
          [attr.aria-checked]="checked()"
          [attr.aria-labelledby]="id + '-label'"
          [attr.aria-busy]="saveStatus() === 'saving' || null"
          [attr.aria-disabled]="isLocked() || null"
          [attr.aria-describedby]="describedBy()"
          (click)="toggle()"
          (blur)="leave()"
        ></button>
      </span>
    </div>

    @if (shownError()) {
      <app-error-text class="mt-1.5" [id]="textId">{{ shownError() }}</app-error-text>
    } @else if (refusalText()) {
      <app-error-text class="mt-1.5" role="alert" [id]="textId">{{ refusalText() }}</app-error-text>
    } @else if (saveStatus() === 'checking') {
      <span
        class="s mt-1.5 flex items-start gap-1.5 font-medium text-warn"
        role="status"
        [id]="textId"
      >
        <app-icon class="mt-0.5" name="nolink" [size]="16" />
        No answer. Checking what is saved.
      </span>
    } @else if (text()) {
      <span class="s m mt-1.5 block" [id]="textId">{{ text() }}</span>
    }
  `,
})
export class SwitchField extends FieldBase implements FormCheckboxControl {
  readonly checked = model(false);

  readonly saveStatus = input<'idle' | 'saving' | 'checking' | 'saved' | 'failed'>('idle');

  /** Why the last change isn't saved: `problem()` of `createImmediateSave`. */
  readonly saveProblem = input<ApiProblem | null>(null);

  /** Hides "Saving" and "Saved" where the change is visible by itself. */
  readonly quiet = input(false, { transform: booleanAttribute });

  /** The switch went back by itself, so this says so. */
  protected readonly refusalText = computed(() => {
    const problem = this.saveStatus() === 'failed' ? this.saveProblem() : null;

    return (
      problem && `Not saved, so it’s ${this.checked() ? 'on' : 'off'} again. ${problem.detail}`
    );
  });

  protected override readonly describedBy = computed(() => {
    const hasText = !!this.text() || !!this.refusalText() || this.saveStatus() === 'checking';

    return hasText ? this.textId : null;
  });

  private readonly control = viewChild.required<ElementRef<HTMLButtonElement>>('control');

  focus(options?: FocusOptions): void {
    this.control().nativeElement.focus(options);
  }

  protected toggle(): void {
    // Not blocked while saving: only the last state counts.
    if (!this.isLocked()) {
      this.checked.set(!this.checked());
    }
  }

  protected statusText(): string {
    if (this.quiet()) {
      return '';
    }

    return { idle: '', saving: 'Saving', checking: '', saved: 'Saved', failed: '' }[
      this.saveStatus()
    ];
  }
}
