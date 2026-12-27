/** A list of names in a form: each with a cross, and a field that adds one on Enter or a comma. */
import { Component, input, model, signal } from '@angular/core';
import { FormValueControl } from '@angular/forms/signals';

import { FieldBase } from '../../../shared/ui/forms/fields/field-base';
import { FieldFrame } from '../../../shared/ui/forms/fields/field-frame';
import { Icon } from '../../../shared/ui/icon/icon';
import { addName } from './edit-values';

@Component({
  selector: 'app-name-list',
  imports: [FieldFrame, Icon],
  host: { class: 'block' },
  template: `
    <app-field-frame [fieldId]="id" [label]="label()" [error]="shownError()">
      @if (value().length) {
        <ul class="row g8 wrap mb-2">
          @for (name of value(); track name) {
            <li class="tag">
              <span class="[overflow-wrap:anywhere]">{{ name }}</span>

              <button type="button" [attr.aria-label]="'Remove ' + name" (click)="remove(name)">
                <app-icon name="x" [size]="14" />
              </button>
            </li>
          }
        </ul>
      }

      <div class="input" [class]="boxClass()">
        <input
          autocomplete="off"
          [id]="id"
          [attr.list]="id + '-offered'"
          [value]="typed()"
          [readOnly]="isLocked()"
          (input)="type($any($event.target).value)"
          (keydown.enter)="add($event)"
          (blur)="add(); leave()"
        />
      </div>

      <datalist [id]="id + '-offered'">
        @for (name of offered(); track name) {
          <option [value]="name"></option>
        }
      </datalist>
    </app-field-frame>
  `,
})
export class NameList extends FieldBase implements FormValueControl<readonly string[]> {
  readonly value = model<readonly string[]>([]);

  /** Names that exist already, offered while typing. */
  readonly offered = input<readonly string[]>([]);

  protected readonly typed = signal('');

  protected type(text: string): void {
    this.typed.set(text);

    if (text.includes(',')) {
      this.add();
    }
  }

  protected add(event?: Event): void {
    if (this.isLocked() || this.typed().trim() === '') {
      return;
    }

    // Enter adds the name; it doesn't save the form.
    event?.preventDefault();
    this.value.set(this.typed().split(',').reduce(addName, this.value()));
    this.typed.set('');
  }

  protected remove(name: string): void {
    if (!this.isLocked()) {
      this.value.set(this.value().filter((one) => one !== name));
    }
  }
}
