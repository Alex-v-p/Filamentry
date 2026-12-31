import { Component, input, output, signal } from '@angular/core';

import { Icon } from '../../../shared/ui/icon/icon';

/** Chosen tags, suggested ones (dashed) and one to write. */
@Component({
  selector: 'app-tag-picker',
  imports: [Icon],
  host: { class: 'col g8' },
  template: `
    <div class="row sp">
      <h2 class="t2">Tags</h2>

      @if (suggested().length > 0) {
        <button type="button" class="btn sm quiet" (click)="add(suggested())">Accept all</button>
      }
    </div>

    <div class="row wrap g8">
      @for (tag of tags(); track tag) {
        <button
          type="button"
          class="tag"
          [attr.aria-label]="'Take off ' + tag"
          (click)="remove(tag)"
        >
          {{ tag }}

          <app-icon name="x" />
        </button>
      }

      @for (tag of suggested(); track tag) {
        <button type="button" class="tag sug" [attr.aria-label]="'Add ' + tag" (click)="add([tag])">
          <app-icon name="plus" />

          {{ tag }}
        </button>
      }
    </div>

    <form class="row g8" (submit)="write($event)">
      <label class="input grow">
        <span class="sr">Write a tag</span>

        <input
          type="text"
          maxlength="40"
          autocomplete="off"
          placeholder="Write a tag"
          [value]="typed()"
          (input)="typed.set($any($event.target).value)"
        />
      </label>

      <button type="submit" class="btn sm">Add tag</button>
    </form>
  `,
})
export class TagPicker {
  readonly tags = input.required<readonly string[]>();

  readonly suggested = input.required<readonly string[]>();

  readonly changed = output<string[]>();

  protected readonly typed = signal('');

  protected add(more: readonly string[]): void {
    const known = new Set(this.tags().map((tag) => tag.toLowerCase()));
    const added = more.filter((tag) => !known.has(tag.toLowerCase()));

    this.changed.emit([...this.tags(), ...added].slice(0, 50));
  }

  protected remove(tag: string): void {
    this.changed.emit(this.tags().filter((one) => one !== tag));
  }

  protected write(event: Event): void {
    event.preventDefault();

    this.commit();
  }

  commit(): void {
    const tag = this.typed().trim();

    if (tag) {
      this.add([tag]);
      this.typed.set('');
    }
  }
}
