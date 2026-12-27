import { Component, computed, input, output } from '@angular/core';

import type { components } from '../../core/api/generated/api';
import { questionTitle } from './question-words';

type Schemas = components['schemas'];

type Question = Schemas['filamentry__imports__schemas_adding__QuestionOut'];
type ShapeRole = Schemas['ShapeRoleIn'];

/** Which part each shape is (B86, B32.21). "A new part" and "Leave it out" are always offered. */
@Component({
  selector: 'app-part-per-shape',
  host: { class: 'panel col g12 p-5' },
  template: `
    <h2 class="t2">{{ title }}</h2>

    @for (row of rows(); track row.key) {
      <label class="field">
        <span class="lab">{{ row.name }}</span>

        <select class="input" (change)="choose(row.index, $any($event.target).value)">
          <option value="" disabled [selected]="row.value === ''">Choose</option>

          @for (part of parts(); track part.id) {
            <option [value]="part.id" [selected]="row.value === part.id">{{ part.name }}</option>
          }

          <option value="new" [selected]="row.value === 'new'">A new part</option>
          <option value="leave" [selected]="row.value === 'leave'">Leave it out</option>
        </select>
      </label>
    }
  `,
})
export class PartPerShape {
  readonly question = input.required<Question>();

  readonly answers = input<readonly ShapeRole[]>([]);

  readonly answered = output<ShapeRole[]>();

  protected readonly title = questionTitle('which_part');

  protected readonly parts = computed(() => {
    const known = new Map<string, string>();

    for (const shape of this.question().shapes ?? []) {
      if (shape.existing_part_id) {
        known.set(shape.existing_part_id, shape.name);
      }
    }

    for (const choice of this.question().choices ?? []) {
      if (choice.part_id) {
        known.set(choice.part_id, choice.part_name ?? choice.model_name);
      }
    }

    return [...known].map(([id, name]) => ({ id, name }));
  });

  protected readonly rows = computed(() =>
    (this.question().shapes ?? []).map((shape, index) => {
      const answer =
        this.answers().find((one) => one.object_keys[0] === shape.object_keys[0]) ?? shape.answer;
      let value = '';

      if (answer) {
        value =
          answer.role === 'part'
            ? (answer.part_id ?? '')
            : answer.role === 'new_part'
              ? 'new'
              : 'leave';
      }

      return { index, key: shape.object_keys.join('|'), name: shape.name, value };
    }),
  );

  protected choose(index: number, value: string): void {
    const shape = (this.question().shapes ?? [])[index];
    const role: ShapeRole['role'] =
      value === 'new' ? 'new_part' : value === 'leave' ? 'leave_out' : 'part';
    const answer: ShapeRole = {
      object_keys: shape.object_keys,
      role,
      part_id: role === 'part' ? value : null,
      name: role === 'new_part' ? shape.name : null,
      kind: shape.kind,
      quantity: shape.quantity,
    };
    const others = this.answers().filter((one) => one.object_keys[0] !== shape.object_keys[0]);

    this.answered.emit([...others, answer]);
  }
}
