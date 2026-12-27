import { Component, computed, input, output } from '@angular/core';

import type { components } from '../../core/api/generated/api';
import { questionTitle } from './question-words';

type Schemas = components['schemas'];

type Question = Schemas['filamentry__imports__schemas_adding__QuestionOut'];
type FileForPlate = Schemas['FileForPlateIn'];
type PlateOutcome = Schemas['PlateOutcomeOut'];

/** Which plate each sliced file of a drop is for (B96). */
@Component({
  selector: 'app-plate-per-file',
  host: { class: 'panel col g12 p-5' },
  template: `
    <h2 class="t2">{{ title }}</h2>

    @for (row of rows(); track row.key) {
      <label class="field">
        <span class="lab">{{ row.label }}</span>

        <select class="input" (change)="choose(row.index, $any($event.target).value)">
          <option value="" disabled [selected]="row.value === ''">Choose a plate</option>

          @for (plate of plates(); track plate.number) {
            <option
              [value]="'plate:' + plate.number"
              [selected]="row.value === 'plate:' + plate.number"
            >
              Plate {{ plate.number }} {{ plate.name }}
            </option>
          }

          @if (offersNewPlate() || row.value === 'new') {
            <option value="new" [selected]="row.value === 'new'">A new plate</option>
          }

          <option value="leave" [selected]="row.value === 'leave'">Leave it out</option>
        </select>
      </label>
    }
  `,
})
export class PlatePerFile {
  readonly question = input.required<Question>();

  readonly plates = input.required<readonly PlateOutcome[]>();

  readonly answers = input<readonly FileForPlate[]>([]);

  /** False where the contents of a new plate can't be given: a new model with several parts. */
  readonly offersNewPlate = input(true);

  readonly answered = output<FileForPlate[]>();

  protected readonly title = questionTitle('plate_per_file');

  protected readonly rows = computed(() =>
    (this.question().files ?? []).map((file, index) => {
      const answer = this.answerFor(file.import_id, file.sliced_plate) ?? file.answer;
      let value = file.best_guess ? `plate:${file.best_guess}` : '';

      if (answer) {
        value =
          answer.role === 'plate'
            ? `plate:${answer.plate}`
            : answer.role === 'new_plate'
              ? 'new'
              : 'leave';
      }

      return {
        index,
        key: `${file.import_id}:${file.sliced_plate ?? ''}`,
        label: file.sliced_plate ? `${file.file_name}, plate ${file.sliced_plate}` : file.file_name,
        value,
      };
    }),
  );

  protected choose(index: number, value: string): void {
    const file = (this.question().files ?? [])[index];
    const role: FileForPlate['role'] =
      value === 'new' ? 'new_plate' : value === 'leave' ? 'leave_out' : 'plate';
    const answer: FileForPlate = {
      import_id: file.import_id,
      sliced_plate: file.sliced_plate,
      role,
      plate: role === 'plate' ? value.slice('plate:'.length) : null,
      contents: [],
    };
    const others = this.answers().filter(
      (one) => one.import_id !== file.import_id || one.sliced_plate !== file.sliced_plate,
    );

    this.answered.emit([...others, answer]);
  }

  private answerFor(importId: string, slicedPlate: string | null): FileForPlate | undefined {
    return this.answers().find(
      (one) => one.import_id === importId && (one.sliced_plate ?? null) === slicedPlate,
    );
  }
}
