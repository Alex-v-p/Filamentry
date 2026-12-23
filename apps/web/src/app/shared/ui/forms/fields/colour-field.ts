import { Component, ElementRef, computed, model, viewChild, viewChildren } from '@angular/core';
import { FormValueControl, transformedValue } from '@angular/forms/signals';

import { ColourText, FilamentColour, SWATCHES, readCode, readColour } from '../values/colour';
import { ColourSwatch } from './colour-swatch';
import { FieldBase, typedMistake } from './field-base';
import { ErrorText } from './field-frame';

const COLUMNS = 4;

const UNKNOWN: ColourText = { name: '', code: '' };

/** Unknown, one of 12 colours, or an own name and code (P6.10, P6.11). `null` is Unknown. */
@Component({
  selector: 'app-colour-field',
  imports: [ColourSwatch, ErrorText],
  templateUrl: './colour-field.html',
})
export class ColourField extends FieldBase implements FormValueControl<FilamentColour | null> {
  readonly value = model<FilamentColour | null>(null);

  protected readonly choices: readonly (FilamentColour | null)[] = [null, ...SWATCHES];

  protected readonly typed = transformedValue<FilamentColour | null, ColourText>(this.value, {
    parse: (text) => {
      const { value, mistakes } = readColour(text);

      if (mistakes.length === 0) {
        return { value };
      }

      // Without a value, so the last good colour stays until this is fixed.
      return {
        error: mistakes.map(({ part, message }) => ({
          ...typedMistake(message, text.name, text.code),
          part,
        })),
      };
    },
    format: (value) => (value ? { name: value.name, code: value.hex } : UNKNOWN),
  });

  protected readonly typedHex = computed(() => readCode(this.typed().code));

  /** The chosen swatch follows the code: a changed name is still that colour. */
  protected readonly chosenIndex = computed(() => {
    const { name, code } = this.typed();

    if (name.trim() === '' && code.trim() === '') {
      return 0;
    }

    return this.choices.findIndex((choice) => choice !== null && choice.hex === this.typedHex());
  });

  protected readonly nameError = computed(() => this.errorOf('name'));

  protected readonly codeError = computed(() => this.errorOf('code'));

  private readonly buttons = viewChildren<ElementRef<HTMLButtonElement>>('choice');

  private readonly nameInput = viewChild.required<ElementRef<HTMLInputElement>>('nameInput');

  private readonly codeInput = viewChild.required<ElementRef<HTMLInputElement>>('codeInput');

  focus(options?: FocusOptions): void {
    const target = this.nameError()
      ? this.nameInput()
      : this.codeError()
        ? this.codeInput()
        : this.buttons()[Math.max(0, this.chosenIndex())];

    target.nativeElement.focus(options);
  }

  protected override typedErrors() {
    return this.typed.parseErrors();
  }

  protected choose(index: number): void {
    if (this.isLocked()) {
      return;
    }

    const colour = this.choices[index];

    this.typed.set(colour ? { name: colour.name, code: colour.hex } : UNKNOWN);
  }

  protected move(event: KeyboardEvent, index: number): void {
    const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -COLUMNS, ArrowDown: COLUMNS }[event.key];

    if (!step) {
      return;
    }

    event.preventDefault();

    if (this.choices[index + step] !== undefined) {
      this.choose(index + step);
      this.buttons()[index + step].nativeElement.focus();
    }
  }

  protected onFocusOut(event: FocusEvent): void {
    const both = event.currentTarget as HTMLElement;

    // From the name to the code is not leaving yet: the code may still follow.
    if (!both.contains(event.relatedTarget as Node | null)) {
      this.tidy();
      this.leave();
    }
  }

  private tidy(): void {
    const value = this.value();
    const { name, code } = this.typed();
    const isReadable = this.typed.parseErrors().length === 0;

    if (isReadable && value && (name !== value.name || code !== value.hex)) {
      this.typed.set({ name: value.name, code: value.hex });
    }
  }

  /** The mistakes of this field say which part they are about; a rule of the form is about both. */
  private errorOf(part: 'name' | 'code'): string | null {
    if (!this.shownError() || this.mistake()) {
      return null;
    }

    const mistake = this.typed
      .parseErrors()
      .find((error) => (error as { part?: string }).part === part);

    return mistake?.message ?? null;
  }
}
