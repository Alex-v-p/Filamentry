import {
  Component,
  DestroyRef,
  ElementRef,
  computed,
  inject,
  input,
  model,
  viewChild,
} from '@angular/core';
import { FormValueControl, transformedValue } from '@angular/forms/signals';

import { Icon } from '../../icon/icon';
import { parseWholeNumber } from '../values/whole-number-text';
import { FieldBase, typedMistake } from './field-base';
import { FieldFrame } from './field-frame';

const REPEAT_AFTER_MS = 500;
const REPEAT_EVERY_MS = 150;

type Direction = -1 | 1;

/** A small whole number to type or tap (P1, P6.8). Holding a button repeats. */
@Component({
  selector: 'app-stepper-field',
  imports: [FieldFrame, Icon],
  templateUrl: './stepper-field.html',
  styles: `
    /* One ring around the whole stepper; the button that has the focus is also filled. */
    .stepper:focus-within {
      outline: 2.5px solid var(--focus);
      outline-offset: 2px;
    }

    .stepper :focus-visible {
      outline: none;
    }
  `,
})
export class StepperField extends FieldBase implements FormValueControl<number | null> {
  readonly value = model<number | null>(null);

  readonly least = input(0);

  readonly most = input<number | null>(null);

  readonly step = input(1);

  /** Stands behind the number: "15 min". */
  readonly unit = input('');

  protected readonly typed = transformedValue<number | null, string>(this.value, {
    parse: (text) => {
      const { value, problem } = parseWholeNumber(text, this.unit());

      if (problem !== null) {
        return { value: null, error: typedMistake(problem, text) };
      }

      // A number out of range stays as typed, with the reason under it.
      const rangeProblem = value === null ? null : this.rangeProblem(value);

      return rangeProblem === null ? { value } : { value, error: typedMistake(rangeProblem, text) };
    },
    format: (value) => this.write(value),
  });

  protected readonly atLeast = computed(() => (this.value() ?? this.least()) <= this.least());

  protected readonly atMost = computed(() => {
    const most = this.most();

    return most !== null && (this.value() ?? this.least()) >= most;
  });

  /** Why a button can't be used, unless there is something more important to say. */
  protected readonly limitText = computed(() => {
    const least = this.least();
    const isAtRealLimit = least !== 0 && this.value() === least;

    return this.text() || (isAtRealLimit ? `At least ${this.write(least)}` : '');
  });

  private readonly control = viewChild.required<ElementRef<HTMLInputElement>>('control');

  private timer: ReturnType<typeof setTimeout> | undefined;

  private hasRepeated = false;

  constructor() {
    super();

    inject(DestroyRef).onDestroy(() => this.release());
  }

  focus(options?: FocusOptions): void {
    this.control().nativeElement.focus(options);
  }

  protected override typedErrors() {
    return this.typed.parseErrors();
  }

  protected hold(event: PointerEvent, direction: Direction): void {
    this.release();
    this.hasRepeated = false;

    if (event.button !== 0) {
      return;
    }

    const repeat = () => {
      this.hasRepeated = true;
      this.change(direction);
      this.timer = setTimeout(repeat, REPEAT_EVERY_MS);
    };

    this.timer = setTimeout(repeat, REPEAT_AFTER_MS);
  }

  protected release(): void {
    clearTimeout(this.timer);
  }

  protected tap(event: MouseEvent, direction: Direction): void {
    const isFromKeyboard = event.detail === 0;

    // The click at the end of holding is not one more step.
    if (isFromKeyboard || !this.hasRepeated) {
      this.change(direction);
    }

    this.hasRepeated = false;
  }

  protected onKey(event: KeyboardEvent): void {
    const direction = { ArrowUp: 1, ArrowDown: -1 }[event.key] as Direction | undefined;

    if (direction) {
      event.preventDefault();
      this.change(direction);
    }
  }

  protected onBlur(): void {
    const normalText = this.write(this.value());

    if (this.value() !== null && this.typed() !== normalText) {
      this.typed.set(normalText);
    }

    this.leave();
  }

  /** To the next step in that direction: from 17 in steps of 5 up to 20, down to 15. */
  private change(direction: Direction): void {
    if (this.isLocked()) {
      return;
    }

    const least = this.least();
    const step = this.step();
    const steps = ((this.value() ?? least) - least) / step;
    const nextSteps = direction > 0 ? Math.floor(steps) + 1 : Math.ceil(steps) - 1;
    const next = Math.max(least, least + nextSteps * step);

    this.typed.set(this.write(Math.min(next, this.most() ?? next)));
  }

  private write(value: number | null): string {
    if (value === null) {
      return '';
    }

    return this.unit() ? `${value} ${this.unit()}` : String(value);
  }

  private rangeProblem(value: number): string | null {
    const least = this.least();
    const most = this.most();
    const isInRange = value >= least && (most === null || value <= most);
    const unit = this.unit() ? ` ${this.unit()}` : '';

    if (isInRange) {
      return null;
    }

    return most === null ? `Use ${least}${unit} or more.` : `Use ${least} to ${most}${unit}.`;
  }
}
