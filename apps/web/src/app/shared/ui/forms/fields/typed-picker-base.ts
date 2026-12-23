import { Directive, ElementRef, WritableSignal, viewChild } from '@angular/core';

import { createPicker } from '../pickers/form-surfaces';
import { FieldBase } from './field-base';

/**
 * A field to type in with a list or calendar that opens on a click or with Down (P6). The focus
 * moves into the picker; typing there closes it and goes on in the field.
 */
@Directive()
export abstract class TypedPickerBase extends FieldBase {
  protected readonly picker = createPicker();

  protected abstract readonly typed: WritableSignal<string>;

  protected readonly control = viewChild.required<ElementRef<HTMLInputElement>>('control');

  /** The whole box: the picker opens below it. It passes the focus on to the input. */
  protected readonly box = viewChild.required<ElementRef<HTMLElement>>('box');

  focus(options?: FocusOptions): void {
    this.control().nativeElement.focus(options);
  }

  protected abstract showPicker(): void;

  /** Writes the value in its normal form. */
  protected abstract tidy(): void;

  protected open(event?: Event): void {
    event?.preventDefault();

    if (!this.isLocked()) {
      this.showPicker();
    }
  }

  protected onBlur(): void {
    // The focus went into the picker, not away from the field.
    if (this.picker.isOpen()) {
      return;
    }

    this.tidy();
    this.leave();
  }

  protected async typeInstead(key: string): Promise<void> {
    await this.picker.close();

    this.focus();
    this.typed.set(key);
  }

  protected leavePicker(): void {
    // The browser moves on from the field, not from the list that is about to go.
    this.focus();
    void this.picker.close();
  }
}
