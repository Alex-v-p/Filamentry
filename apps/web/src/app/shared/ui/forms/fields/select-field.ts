import {
  Component,
  ElementRef,
  input,
  linkedSignal,
  model,
  output,
  viewChild,
} from '@angular/core';
import { FormValueControl } from '@angular/forms/signals';

import { FilamentDot } from '../../filament/filament-dot';
import { Icon } from '../../icon/icon';
import { createPicker } from '../pickers/form-surfaces';
import { PickList, PickListData, PickListStatus, PickOption } from '../pickers/pick-list';
import { FieldBase } from './field-base';
import { FieldFrame } from './field-frame';

export const LEAST_LIST_WIDTH = 240;

interface ChosenSource<Value> {
  value: Value | null;
  options: readonly PickOption<Value>[];
  valueText: string | null;
}

/** Opens a list to choose from (P1, P2.6 to P2.9). `null` is not chosen yet. */
@Component({
  selector: 'app-select-field',
  imports: [FieldFrame, FilamentDot, Icon],
  template: `
    <app-field-frame
      [fieldId]="id"
      [label]="label()"
      [hideLabel]="hideLabel()"
      [optional]="optional()"
      [error]="shownError()"
      [text]="text()"
    >
      <button
        #control
        type="button"
        class="input justify-between gap-2 text-left"
        aria-haspopup="listbox"
        [id]="id"
        [class]="picker.isOpen() ? 'border-ink bg-hover' : boxClass()"
        [attr.aria-labelledby]="id + '-label ' + id + '-value'"
        [attr.aria-expanded]="picker.isOpen()"
        [attr.aria-disabled]="isLocked() || null"
        [attr.aria-invalid]="shownError() ? true : null"
        [attr.aria-describedby]="describedBy()"
        [attr.aria-busy]="status() === 'loading' || null"
        (click)="open()"
        (keydown.arrowdown)="open($event)"
        (blur)="onBlur()"
      >
        <span class="flex min-w-0 items-center gap-2" [id]="id + '-value'">
          @if (chosen(); as option) {
            @if (option.dot !== undefined) {
              <app-filament-dot [colour]="option.dot" />
            }

            <span class="wrap-anywhere">{{ option.text }}</span>
          } @else {
            <span class="m">{{ placeholder() }}</span>
          }
        </span>

        @if (status() === 'loading') {
          <span class="spin" aria-hidden="true"></span>
        } @else {
          <app-icon name="down" />
        }
      </button>
    </app-field-frame>
  `,
})
export class SelectField<Value> extends FieldBase implements FormValueControl<Value | null> {
  readonly value = model<Value | null>(null);

  readonly options = input.required<readonly PickOption<Value>[]>();

  readonly status = input<PickListStatus>('ready');

  readonly placeholder = input('Choose');

  /** The current value in words, for as long as the options that say it aren't there. */
  readonly valueText = input<string | null>(null);

  readonly emptyText = input<((query: string) => string) | undefined>(undefined);

  readonly failedText = input<string | undefined>(undefined);

  /** Offers `Create “garden”` when nothing is found; `created` then says the name. */
  readonly canCreate = input(false);

  readonly created = output<string>();

  /** Try again in a list that didn't load. */
  readonly retry = output<void>();

  protected readonly picker = createPicker();

  /** The current value stays readable while the options load, fail or no longer contain it. */
  protected readonly chosen = linkedSignal<ChosenSource<Value>, PickOption<Value> | null>({
    source: () => ({
      value: this.value(),
      options: this.options(),
      valueText: this.valueText(),
    }),
    computation: ({ value, options, valueText }, previous) => {
      const option = options.find((candidate) => candidate.value === value);

      if (option || value === null) {
        return option ?? null;
      }

      if (valueText !== null) {
        return { value, text: valueText };
      }

      return previous?.value?.value === value ? previous.value : null;
    },
  });

  private readonly control = viewChild.required<ElementRef<HTMLButtonElement>>('control');

  focus(options?: FocusOptions): void {
    this.control().nativeElement.focus(options);
  }

  protected open(event?: Event): void {
    event?.preventDefault();

    if (this.isLocked()) {
      return;
    }

    const origin = this.control().nativeElement;
    const data: PickListData<Value> = {
      label: this.label(),
      options: this.options,
      status: this.status,
      selected: this.value(),
      emptyText: this.emptyText(),
      failedText: this.failedText(),
      retry: () => this.retry.emit(),
      create: this.canCreate() ? (name) => this.create(name) : undefined,
      choose: (value) => {
        this.value.set(value);
        void this.close();
      },
      leave: () => {
        // The browser moves on from the field, not from the list that is about to go.
        origin.focus();
        void this.close();
      },
    };

    this.picker.open(PickList<Value>, {
      kind: 'list',
      title: this.label(),
      origin,
      width: Math.max(origin.offsetWidth, LEAST_LIST_WIDTH),
      data,
    });
  }

  protected onBlur(): void {
    // The focus went into the list, not away from the field.
    if (!this.picker.isOpen()) {
      this.leave();
    }
  }

  private create(name: string): void {
    this.created.emit(name);
    void this.close();
  }

  private close(): Promise<void> {
    return this.picker.close();
  }
}
