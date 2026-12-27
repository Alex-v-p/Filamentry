import { Component, computed, input, output } from '@angular/core';

import type { components } from '../../core/api/generated/api';
import { questionTitle } from './question-words';

type PlateCopies = components['schemas']['PlateCopiesIn'];

export interface PlatePart {
  id: string;
  name: string;
}

/** What is on a new plate, for a model with several parts (B32.33). */
@Component({
  selector: 'app-new-plate',
  host: { class: 'panel col g8 p-5' },
  template: `
    <h2 class="t2 [overflow-wrap:anywhere]">{{ title }} {{ fileName() }}</h2>

    @for (part of parts(); track part.id) {
      <label class="row wrap g12">
        <span class="min-w-32 grow [overflow-wrap:anywhere]">{{ part.name }}</span>

        <input
          class="input w-24"
          type="number"
          min="0"
          max="99"
          [attr.aria-label]="labelOf(part)"
          [value]="copiesOf(part.id)"
          (change)="change(part.id, $event)"
        />
      </label>
    }

    @if (isEmpty()) {
      <p class="s m">Put at least one copy on it.</p>
    }
  `,
})
export class NewPlate {
  readonly parts = input.required<readonly PlatePart[]>();

  readonly contents = input<readonly PlateCopies[]>([]);

  /** Of the sliced file, when there is a block per file. */
  readonly fileName = input('');

  readonly answered = output<PlateCopies[]>();

  protected readonly title = questionTitle('new_plate_contents');

  protected readonly isEmpty = computed(() => !this.contents().some((one) => one.copies > 0));

  protected labelOf(part: PlatePart): string {
    const file = this.fileName() ? `, ${this.fileName()}` : '';

    return `Copies of ${part.name}${file}`;
  }

  protected copiesOf(partId: string): number {
    return this.contents().find((one) => one.part_id === partId)?.copies ?? 0;
  }

  protected change(partId: string, event: Event): void {
    const field = event.target as HTMLInputElement;
    const copies = Math.min(99, Math.max(0, Math.trunc(Number(field.value)) || 0));
    const others = this.contents().filter((one) => one.part_id !== partId);

    field.value = String(copies);
    this.answered.emit([...others, ...(copies > 0 ? [{ part_id: partId, copies }] : [])]);
  }
}
