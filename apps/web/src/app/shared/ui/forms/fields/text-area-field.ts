import {
  Component,
  ElementRef,
  afterRenderEffect,
  computed,
  input,
  model,
  viewChild,
} from '@angular/core';
import { FormValueControl } from '@angular/forms/signals';

import { MAX_NOTES_LENGTH, textLength } from '../values/text-rules';
import { countText } from '../values/whole-number-text';
import { FieldBase } from './field-base';
import { FieldFrame } from './field-frame';

const MOST_LINES = 8;

/** The counter appears when an eighth of the room is left: from 3,500 of 4,000. */
const COUNT_FROM_SHARE = 0.875;

/** Several lines of text. Grows to 8 lines, then scrolls (P1). */
@Component({
  selector: 'app-text-area-field',
  imports: [FieldFrame],
  template: `
    <app-field-frame
      [fieldId]="id"
      [label]="label()"
      [hideLabel]="hideLabel()"
      [optional]="optional()"
      [error]="shownError()"
      [text]="counter() || text()"
    >
      <textarea
        #control
        class="block min-h-18 w-full resize-y rounded-m border px-3.5 py-2.5"
        rows="2"
        [id]="id"
        [class]="areaClass()"
        [value]="value()"
        [readOnly]="isLocked()"
        [attr.aria-disabled]="isLocked() || null"
        [attr.aria-invalid]="shownError() ? true : null"
        [attr.aria-describedby]="counter() || text() ? textId : null"
        (input)="value.set(control.value)"
        (blur)="leave()"
      ></textarea>
    </app-field-frame>
  `,
})
export class TextAreaField extends FieldBase implements FormValueControl<string> {
  readonly value = model('');

  /** Typing more is allowed; the form's `lengthRule` stops the saving. */
  readonly most = input(MAX_NOTES_LENGTH);

  protected readonly counter = computed(() => {
    const length = textLength(this.value());

    return length >= this.most() * COUNT_FROM_SHARE
      ? `${countText(length)} of ${countText(this.most())} characters`
      : '';
  });

  protected readonly areaClass = computed(() => {
    if (this.isLocked()) {
      return this.boxClass();
    }

    return this.shownError()
      ? 'border-2 border-bad bg-surface'
      : 'border-line-strong bg-surface hover:border-ink';
  });

  private readonly control = viewChild.required<ElementRef<HTMLTextAreaElement>>('control');

  constructor() {
    super();

    afterRenderEffect(() => {
      this.value();
      growToText(this.control().nativeElement);
    });
  }

  focus(options?: FocusOptions): void {
    this.control().nativeElement.focus(options);
  }
}

/** Only ever larger, so that a height the owner dragged stays. */
function growToText(area: HTMLTextAreaElement): void {
  const style = getComputedStyle(area);
  const borders = area.offsetHeight - area.clientHeight;
  const padding = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
  const most = parseFloat(style.lineHeight) * MOST_LINES + padding + borders;
  const needed = Math.min(area.scrollHeight + borders, most);

  if (needed > area.offsetHeight) {
    area.style.height = `${needed}px`;
  }
}
