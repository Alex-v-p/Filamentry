import {
  Component,
  ElementRef,
  computed,
  input,
  linkedSignal,
  model,
  output,
  viewChild,
} from '@angular/core';
import { FormValueControl } from '@angular/forms/signals';

import { Icon } from '../../icon/icon';
import { PickListState, PickOption, PickPictureView, openPickList } from '../../surface';
import { createPicker } from '../pickers/form-surfaces';
import { FieldBase } from './field-base';
import { FieldFrame } from './field-frame';

const DIDNT_LOAD = 'The list didn’t load';

interface ChosenSource<Value> {
  value: Value | null;
  options: readonly PickOption<Value>[];
  valueText: string | null;
}

/** Opens a list to choose from (P1, P2.6 to P2.9). `null` is not chosen yet. */
@Component({
  selector: 'app-select-field',
  imports: [FieldFrame, Icon, PickPictureView],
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
            <!-- A spool drawing is too large for the field. -->
            @if (option.picture?.kind === 'dot') {
              <app-pick-picture [picture]="option.picture!" />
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

  readonly status = input<PickListState<Value>['status']>('ready');

  readonly placeholder = input('Choose');

  /** The current value in words, for as long as the options that say it aren't there. */
  readonly valueText = input<string | null>(null);

  /** "The spools didn’t load" */
  readonly failedText = input(DIDNT_LOAD);

  /** Offers `Create “garden”` when nothing is found; `created` then says the name. */
  readonly canCreate = input(false);

  /** With `canCreate`: "No collection called “garden”". */
  readonly emptyText = input((typed: string) => `Nothing called “${typed}”`);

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

  private readonly listState = computed<PickListState<Value>>(() => {
    switch (this.status()) {
      case 'loading':
        return { status: 'loading', overdue: this.failedText() };
      case 'failed':
        return { status: 'failed', text: this.failedText() };
      case 'ready':
        return { status: 'ready', options: this.options() };
    }
  });

  private readonly control = viewChild.required<ElementRef<HTMLButtonElement>>('control');

  focus(options?: FocusOptions): void {
    this.control().nativeElement.focus(options);
  }

  protected async open(event?: Event): Promise<void> {
    event?.preventDefault();

    if (this.isLocked()) {
      return;
    }

    const result = await this.picker.open((surfaces) =>
      openPickList(surfaces, {
        title: this.label(),
        origin: this.control().nativeElement,
        state: this.listState,
        chosen: this.value() ?? undefined,
        create: this.canCreate()
          ? { nothingFound: this.emptyText(), label: (typed) => `Create “${typed}”` }
          : undefined,
        retry: () => this.retry.emit(),
      }),
    );

    if (!result) {
      return;
    }

    if ('picked' in result) {
      this.value.set(result.picked);
    } else {
      this.created.emit(result.created);
    }
  }

  protected onBlur(): void {
    // The focus went into the list, not away from the field.
    if (!this.picker.isOpen()) {
      this.leave();
    }
  }
}
