import { Component, ElementRef, booleanAttribute, input, model, viewChild } from '@angular/core';
import { FormCheckboxControl } from '@angular/forms/signals';

import { FieldBase } from './field-base';
import { ErrorText } from './field-frame';

/**
 * On or off (P1, P7.11). On a phone the switch can be tapped in 44 px, without looking bigger. With `saveStatus` it is a switch that saves at once: see
 * `createImmediateSave`.
 */
@Component({
  selector: 'app-switch-field',
  imports: [ErrorText],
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
          [class]="
            isLocked()
              ? 'cursor-not-allowed border-line bg-hover'
              : checked()
                ? ''
                : 'hover:border-ink hover:bg-hover active:translate-y-px active:bg-selected'
          "
          [class.opacity-70]="saveStatus() === 'saving'"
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
    } @else if (text()) {
      <span class="s m mt-1.5 block" [id]="textId">{{ text() }}</span>
    }
  `,
})
export class SwitchField extends FieldBase implements FormCheckboxControl {
  readonly checked = model(false);

  readonly saveStatus = input<'idle' | 'saving' | 'saved' | 'failed'>('idle');

  /** Hides "Saving" and "Saved" where the change is visible by itself. */
  readonly quiet = input(false, { transform: booleanAttribute });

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

    return { idle: '', saving: 'Saving', saved: 'Saved', failed: '' }[this.saveStatus()];
  }
}
