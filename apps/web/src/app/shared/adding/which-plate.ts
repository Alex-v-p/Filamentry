import { Component, computed, input, output } from '@angular/core';
import { RouterLink } from '@angular/router';

import type { components } from '../../core/api/generated/api';
import { questionTitle } from './question-words';

type Schemas = components['schemas'];

type Question = Schemas['filamentry__imports__schemas_adding__QuestionOut'];
type Choice = Schemas['ChoiceOut'];
type BelongsTo = Schemas['BelongsTo'];

const REASONS: Record<string, string> = {
  same_file: 'Exactly the same file.',
  same_name: 'Same name.',
  same_shapes: 'Same shapes.',
  name_in_file_name: 'Its name is in the file name.',
  shared_word: 'Its name shares a word with the file.',
  same_plates: 'The plates are the same.',
  plate_name: 'The plate name fits.',
  same_figures: 'Same grams and time.',
};

function choiceWords(choice: Choice): string {
  const model = choice.model_name;
  const part = choice.part_name ? `${model}, ${choice.part_name}` : model;

  switch (choice.kind) {
    case 'plate':
      return `Plate ${choice.plate_number}${choice.plate_name ? `, ${choice.plate_name}` : ''} of ${model}`;
    case 'project':
      return `The project of ${model}`;
    case 'revision':
      return `The same part: ${part}, revision ${choice.revision_label}, sliced again`;
    case 'new_revision':
      return `A new revision of ${part}`;
    case 'first_shape':
      return `The shape of ${model}`;
    case 'new_plate':
      return `A new plate of ${model}`;
    default:
      return `Add it to ${model}`;
  }
}

export function toBelongsTo(choice: Choice): BelongsTo {
  return {
    kind: choice.kind,
    model_id: choice.model_id,
    revision_id: choice.revision_id,
    part_id: choice.part_id,
    plate_id: choice.plate_id,
    contents: [],
  };
}

interface Option {
  value: string;
  words: string;
  reasons: string;
  belongsTo: BelongsTo;
}

/** Where the file belongs: every question that offers models, revisions or plates. */
@Component({
  selector: 'app-which-plate',
  imports: [RouterLink],
  host: { class: 'panel col g8 p-5' },
  template: `
    <h2 class="t2">{{ title() }}</h2>

    @if (sameFile(); as known) {
      <p class="s">
        <a class="link" [routerLink]="['/models', known.model_id]">
          Open {{ known.model_name }}, which has it already
        </a>
      </p>
    }

    <fieldset class="col g8">
      <legend class="sr">{{ title() }}</legend>

      @for (option of options(); track option.value) {
        <label class="radio">
          <input
            type="radio"
            name="belongs-to"
            [checked]="option.value === chosen()"
            (change)="answered.emit(option.belongsTo)"
          />

          <span>
            {{ option.words }}

            @if (option.reasons) {
              <span class="s m block">{{ option.reasons }}</span>
            }

            @if (hints()[option.belongsTo.kind]; as hint) {
              <span class="s m block">{{ hint }}</span>
            }
          </span>
        </label>
      }
    </fieldset>
  `,
})
export class WhichPlate {
  readonly question = input.required<Question>();

  /** What the owner chose before; null when nothing was chosen. */
  readonly answer = input<BelongsTo | null>(null);

  readonly answered = output<BelongsTo>();

  /** The words of the last choice, which adds nothing to what is there. */
  readonly separateWords = input('A new model');

  /** Off where the files can only go to this model. */
  readonly offersSeparate = input(true);

  /** Only where its contents can be given, and not for a file with several plates. */
  readonly offersNewPlate = input(false);

  /** A line under the choices of a kind, saying what follows. */
  readonly hints = input<Partial<Record<BelongsTo['kind'], string>>>({});

  protected readonly title = computed(() => questionTitle(this.question().code));

  /** A file that is here already is opened, not added to the same place again. */
  protected readonly sameFile = computed(() =>
    this.question().code === 'same_file' ? (this.question().choices?.[0] ?? null) : null,
  );

  protected readonly options = computed<Option[]>(() => {
    const isSameFile = this.question().code === 'same_file';
    const choices = isSameFile ? [] : this.withOtherWays(this.question().choices ?? []);
    const options = choices.map((choice) => {
      const belongsTo = toBelongsTo(choice);

      return {
        value: valueOf(belongsTo),
        words: choiceWords(choice),
        reasons: (choice.reasons ?? [])
          .map((reason) => REASONS[reason])
          .filter(Boolean)
          .join(' '),
        belongsTo,
      };
    });

    if (!this.offersSeparate()) {
      return options;
    }

    const separate: BelongsTo = { kind: 'new_model', contents: [] };

    options.push({
      value: valueOf(separate),
      words: isSameFile ? 'Keep a separate entry' : this.separateWords(),
      reasons: '',
      belongsTo: separate,
    });

    return options;
  });

  /**
   * The server names what looks alike. The other ways to file it with the same model are added
   * here: a new revision of a close shape (B11), and a new plate as the last plate choice.
   */
  private withOtherWays(choices: readonly Choice[]): Choice[] {
    const code = this.question().code;

    if (code === 'close_shape') {
      return choices.flatMap((choice) =>
        choice.kind === 'revision' ? [choice, { ...choice, kind: 'new_revision' }] : [choice],
      );
    }

    if (code !== 'which_plate' || !this.offersNewPlate()) {
      return [...choices];
    }

    const models = new Map(choices.map((choice) => [choice.model_id, choice]));
    const newPlates = [...models.values()].map((choice) => ({
      ...choice,
      kind: 'new_plate' as const,
      plate_id: null,
      plate_number: null,
      plate_name: null,
      reasons: [],
    }));

    return [...choices, ...newPlates];
  }

  protected readonly chosen = computed(() => {
    const answer = this.answer();

    return answer ? valueOf(answer) : null;
  });
}

function valueOf(belongsTo: BelongsTo): string {
  const { kind, model_id: model, revision_id: revision, plate_id: plate } = belongsTo;

  return [kind, model, revision, plate].map((part) => part ?? '').join(':');
}
