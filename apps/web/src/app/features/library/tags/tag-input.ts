/** The "Add tags" field with its list of matching tags. */
import {
  Component,
  ElementRef,
  computed,
  input,
  linkedSignal,
  model,
  output,
  signal,
  viewChild,
} from '@angular/core';
import { FormValueControl } from '@angular/forms/signals';

import { Icon } from '../../../shared/ui/icon/icon';
import { TagInfo, isTooLong, splitTyped, tagSuggestions } from './tag-suggestions';
import { FieldBase } from '../../../shared/ui/forms/fields/field-base';
import { FieldFrame } from '../../../shared/ui/forms/fields/field-frame';

const commas = (text: string): number => text.split(',').length - 1;

/** The field holds a word that was too long to become a tag. */
const holdsRefused = (text: string): boolean => text.split(',').some(isTooLong);

@Component({
  selector: 'app-tag-input',
  imports: [FieldFrame, Icon],
  template: `
    <app-field-frame [fieldId]="id" [label]="label()" [error]="shownError()">
      <div class="input" [class]="boxClass()">
        <input
          #control
          role="combobox"
          autocomplete="off"
          aria-autocomplete="list"
          [id]="id"
          [attr.aria-controls]="id + '-list'"
          [attr.aria-expanded]="isListShown()"
          [attr.aria-activedescendant]="isListShown() ? id + '-option-' + active() : null"
          [attr.aria-invalid]="shownError() ? true : null"
          [attr.aria-describedby]="describedBy()"
          [value]="value()"
          [readOnly]="isLocked()"
          (input)="type(control.value)"
          (keydown)="onKey($event)"
          (blur)="leave()"
        />
      </div>
    </app-field-frame>

    @if (isListShown()) {
      <ul
        class="mt-1 rounded-m border border-line bg-surface p-1.5"
        role="listbox"
        aria-label="Matching tags"
        [id]="id + '-list'"
      >
        @for (suggestion of suggestions(); track suggestion.name; let index = $index) {
          <li
            class="row sp min-h-11 cursor-pointer rounded-s px-3"
            role="option"
            [id]="id + '-option-' + index"
            [attr.aria-selected]="index === active()"
            [class.bg-hover]="index === active()"
            (mousedown)="$event.preventDefault()"
            (click)="take(suggestion.name)"
          >
            @if (suggestion.models === null) {
              <span class="row g8">
                <app-icon name="plus" />
                Add “{{ suggestion.name }}”
              </span>
            } @else {
              <span class="[overflow-wrap:anywhere]">{{ suggestion.name }}</span>

              <span class="s m">
                {{ suggestion.models }} {{ suggestion.models === 1 ? 'model' : 'models' }}
              </span>
            }
          </li>
        }
      </ul>
    }
  `,
  host: { class: 'block' },
})
export class TagInput extends FieldBase implements FormValueControl<string> {
  /** The word that is still in the field. */
  readonly value = model('');

  readonly tags = input<readonly TagInfo[]>([]);

  /** Tags that are added already, so that they aren't offered again. */
  readonly added = input<readonly string[]>([]);

  readonly picked = output<string[]>();

  private readonly control = viewChild.required<ElementRef<HTMLInputElement>>('control');

  private readonly isClosed = signal(false);

  protected readonly suggestions = computed(() =>
    tagSuggestions(this.value(), this.tags(), this.added()),
  );

  /** The first row is marked, again after every change of the word. */
  protected readonly active = linkedSignal({ source: this.value, computation: () => 0 });

  protected readonly isListShown = computed(
    () => !this.isClosed() && !this.isLocked() && this.suggestions().length > 0,
  );

  protected type(text: string): void {
    this.isClosed.set(false);

    // While a refused long word is being shortened, only a new comma splits again: else it
    // would become a tag as soon as it is short enough, cut off in the middle.
    if (holdsRefused(this.value()) && commas(text) <= commas(this.value())) {
      this.value.set(text);
      return;
    }

    const { words, rest } = splitTyped(text);

    this.pick(words, rest);
  }

  protected take(name: string): void {
    this.pick([name], '');
  }

  /**
   * Hands over the words that fit. Those that are too long stay in the field with their mistake,
   * before what is still being typed, so that nothing typed is lost.
   */
  private pick(words: readonly string[], rest: string): void {
    const tooLong = words.filter(isTooLong);
    const fitting = words.filter((word) => !isTooLong(word));

    if (tooLong.length > 0) {
      const held = [...tooLong, rest.trim()].filter(Boolean).join(', ');

      this.value.set(held);
      // The value may be what it was, which leaves a typed comma standing in the field.
      this.control().nativeElement.value = held;
      // As on leaving the field: the mistake shows at once.
      this.leave();
    } else {
      this.value.set(rest);
    }

    if (fitting.length > 0) {
      this.picked.emit(fitting);
    }
  }

  protected onKey(event: KeyboardEvent): void {
    if (!this.isListShown()) {
      return;
    }

    const count = this.suggestions().length;

    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      const step = event.key === 'ArrowDown' ? 1 : -1;

      this.active.set((this.active() + step + count) % count);
    } else if (event.key === 'Enter' && !event.isComposing) {
      this.take(this.suggestions()[this.active()].name);
    } else if (event.key === 'Escape') {
      // Only the list closes, not the dialog around it.
      event.stopPropagation();
      this.isClosed.set(true);
    } else {
      return;
    }

    event.preventDefault();
  }
}
