import {
  Component,
  Directive,
  ElementRef,
  booleanAttribute,
  input,
  model,
  viewChildren,
} from '@angular/core';
import { FormValueControl } from '@angular/forms/signals';

import { FieldBase } from './field-base';
import { FieldFrame } from './field-frame';

export interface Choice<Value> {
  value: Value;
  text: string;

  /** Why it can't be chosen. It keeps its place and can still get the focus. */
  unavailable?: string;
}

/** What radios and tick boxes share: a list of choices and leaving the group as a whole. */
@Directive()
abstract class ChoiceBase<Value> extends FieldBase {
  readonly choices = input.required<readonly Choice<Value>[]>();

  protected readonly boxes = viewChildren<ElementRef<HTMLInputElement>>('box');

  focus(options?: FocusOptions): void {
    const boxes = this.boxes().map((box) => box.nativeElement);

    (boxes.find((box) => box.checked) ?? boxes[0])?.focus(options);
  }

  protected isBlocked(choice: Choice<Value>): boolean {
    return this.isLocked() || !!choice.unavailable;
  }

  protected blockClick(event: Event, choice: Choice<Value>): void {
    if (this.isBlocked(choice)) {
      event.preventDefault();
    }
  }

  protected onFocusOut(event: FocusEvent): void {
    const group = event.currentTarget as HTMLElement;

    if (!group.contains(event.relatedTarget as Node | null)) {
      this.leave();
    }
  }
}

/** Exactly one is on (P1). */
@Component({
  selector: 'app-radio-field',
  imports: [FieldFrame],
  template: `
    <app-field-frame
      group
      [fieldId]="id"
      [label]="label()"
      [hideLabel]="hideLabel()"
      [optional]="optional()"
      [error]="shownError()"
      [text]="text()"
      (focusout)="onFocusOut($event)"
    >
      <div>
        @for (choice of choices(); track choice.value; let index = $index) {
          <label class="radio" [class.mt-1]="index > 0" [class.text-ink-2]="isBlocked(choice)">
            <input
              #box
              type="radio"
              [name]="id"
              [checked]="choice.value === value()"
              [attr.aria-disabled]="isBlocked(choice) || null"
              [attr.aria-invalid]="shownError() ? true : null"
              [attr.aria-describedby]="choice.unavailable ? id + '-reason-' + index : describedBy()"
              (click)="blockClick($event, choice)"
              (change)="choose(choice)"
              (keydown)="skipBlocked($event, index)"
            />

            <span>{{ choice.text }}</span>
          </label>

          @if (choice.unavailable) {
            <span class="s m mt-1.5 block" [id]="id + '-reason-' + index">
              {{ choice.unavailable }}
            </span>
          }
        }
      </div>
    </app-field-frame>
  `,
})
export class RadioField<Value> extends ChoiceBase<Value> implements FormValueControl<Value | null> {
  readonly value = model<Value | null>(null);

  protected choose(choice: Choice<Value>): void {
    if (!this.isBlocked(choice)) {
      this.value.set(choice.value);
    }
  }

  /** Arrow keys choose in a radio group, so they only move the focus past what can't be chosen. */
  protected skipBlocked(event: KeyboardEvent, index: number): void {
    const forward = ['ArrowDown', 'ArrowRight'].includes(event.key);
    const backward = ['ArrowUp', 'ArrowLeft'].includes(event.key);

    if (!forward && !backward) {
      return;
    }

    event.preventDefault();

    const count = this.choices().length;
    const target = (index + (forward ? 1 : -1) + count) % count;

    this.boxes()[target].nativeElement.focus();
    this.choose(this.choices()[target]);
  }
}

/** Several can be on (P1). The value holds the chosen ones in the order of the list. */
@Component({
  selector: 'app-check-group-field',
  imports: [FieldFrame],
  template: `
    <app-field-frame
      group
      [fieldId]="id"
      [label]="label()"
      [hideLabel]="hideLabel()"
      [optional]="optional()"
      [error]="shownError()"
      [text]="text()"
      (focusout)="onFocusOut($event)"
    >
      <div>
        @for (choice of choices(); track choice.value; let index = $index) {
          <label class="check" [class.mt-1]="index > 0" [class.text-ink-2]="isBlocked(choice)">
            <input
              #box
              type="checkbox"
              [checked]="value().includes(choice.value)"
              [attr.aria-disabled]="isBlocked(choice) || null"
              [attr.aria-invalid]="shownError() ? true : null"
              [attr.aria-describedby]="choice.unavailable ? id + '-reason-' + index : describedBy()"
              (click)="blockClick($event, choice)"
              (change)="toggle(choice)"
            />

            <span>{{ choice.text }}</span>
          </label>

          @if (choice.unavailable) {
            <span class="s m mt-1.5 block" [id]="id + '-reason-' + index">
              {{ choice.unavailable }}
            </span>
          }
        }
      </div>
    </app-field-frame>
  `,
})
export class CheckGroupField<Value>
  extends ChoiceBase<Value>
  implements FormValueControl<readonly Value[]>
{
  readonly value = model<readonly Value[]>([]);

  protected toggle(choice: Choice<Value>): void {
    const chosen = new Set(this.value());

    if (!chosen.delete(choice.value)) {
      chosen.add(choice.value);
    }

    this.value.set(
      this.choices()
        .map(({ value }) => value)
        .filter((value) => chosen.has(value)),
    );
  }
}

/** 2 to 4 short options next to each other (P1). One tab stop; the arrow keys choose. */
@Component({
  selector: 'app-segmented-field',
  imports: [FieldFrame],
  template: `
    <app-field-frame
      group
      [fieldId]="id"
      [label]="label()"
      [hideLabel]="hideLabel()"
      [error]="shownError()"
      [text]="text()"
      (focusout)="leave()"
    >
      <div>
        <div class="seg" [class.compact]="compact()">
          @for (choice of choices(); track choice.value; let index = $index) {
            <button
              #option
              type="button"
              [class]="classOf(choice)"
              [tabIndex]="index === tabStop() ? 0 : -1"
              [attr.aria-pressed]="choice.value === value()"
              [attr.aria-disabled]="isLocked() || null"
              [attr.aria-describedby]="describedBy()"
              (click)="choose(index)"
              (keydown)="move($event, index)"
            >
              {{ choice.text }}
            </button>
          }
        </div>
      </div>
    </app-field-frame>
  `,
  styles: `
    .compact button {
      padding: 0 12px;
    }

    /* The ring goes around the whole choice, because the arrow keys choose at once. */
    .seg:has(:focus-visible) {
      outline: 2.5px solid var(--focus);
      outline-offset: 2px;
    }

    .seg :focus-visible {
      outline: none;
    }
  `,
})
export class SegmentedField<Value> extends FieldBase implements FormValueControl<Value | null> {
  readonly value = model<Value | null>(null);

  readonly choices = input.required<readonly Choice<Value>[]>();

  readonly compact = input(false, { transform: booleanAttribute });

  private readonly options = viewChildren<ElementRef<HTMLButtonElement>>('option');

  focus(options?: FocusOptions): void {
    this.options()[this.tabStop()]?.nativeElement.focus(options);
  }

  protected tabStop(): number {
    return Math.max(
      0,
      this.choices().findIndex(({ value }) => value === this.value()),
    );
  }

  /** While locked only the other choices fade: the chosen one stays readable (P1). */
  protected classOf(choice: Choice<Value>): string {
    if (choice.value === this.value()) {
      return '';
    }

    return this.isLocked() ? 'text-ink-2' : 'hover:bg-hover active:bg-selected';
  }

  protected choose(index: number): void {
    if (!this.isLocked()) {
      this.value.set(this.choices()[index].value);
    }
  }

  protected move(event: KeyboardEvent, index: number): void {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];

    if (!step || this.isLocked()) {
      return;
    }

    const target = index + step;

    event.preventDefault();

    if (this.choices()[target]) {
      this.choose(target);
      this.options()[target].nativeElement.focus();
    }
  }
}
