import {
  Component,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  effect,
  inject,
  input,
  linkedSignal,
  model,
  signal,
  untracked,
  viewChildren,
} from '@angular/core';
import { FormValueControl, transformedValue } from '@angular/forms/signals';

import { Button } from '../../button/button';
import { Icon } from '../../icon/icon';
import { PhoneForm } from '../../surface';
import { createPicker } from '../pickers/form-surfaces';
import { openTimeList } from '../pickers/time-list';
import {
  EVERY_DAY,
  HoursContext,
  HoursGroup,
  HoursMistake,
  HoursPart,
  HoursRow,
  HoursText,
  endsNextDay,
  readHours,
} from '../values/hours';
import { parseTime } from '../values/time-text';
import { FieldBase, typedMistake } from './field-base';
import { ErrorText } from './field-frame';
import { injectLocalNow } from './local-now';

type RevealedKeys = ReadonlySet<string>;

/** Whether two readings are the same hours, whoever built the arrays. */
function isSameRows(first: readonly HoursRow[], second: readonly HoursRow[]): boolean {
  return (
    first.length === second.length &&
    first.every((row, index) => row.from === second[index].from && row.to === second[index].to)
  );
}

function keyOf({ row, part }: { row: number; part: HoursPart }): string {
  return `${row}-${part}`;
}

/**
 * Rows of hours that repeat, such as when the owner can swap plates (P6.5, P6.6). Every mistake
 * stands under its own row; an overlap is never fixed silently. On a phone there is no time list:
 * a tap on a field opens the number keyboard.
 */
@Component({
  selector: 'app-hours-field',
  imports: [Button, ErrorText, Icon],
  templateUrl: './hours-field.html',
})
export class HoursField extends FieldBase implements FormValueControl<readonly HoursRow[]> {
  readonly value = model<readonly HoursRow[]>([]);

  /** The days of the week these rows stand for, 0 for Monday. */
  readonly days = input<readonly number[]>(EVERY_DAY);

  /** The other groups of the week, which these rows can't overlap either. */
  readonly others = input<readonly HoursGroup[]>([]);

  protected readonly isPhone = inject(PhoneForm).isPhone;

  // Compared by content: a caller may build the same groups anew on every change.
  private readonly context = computed<HoursContext>(
    () => ({ days: this.days(), others: this.others() }),
    { equal: (first, second) => JSON.stringify(first) === JSON.stringify(second) },
  );

  protected readonly parts: readonly HoursPart[] = ['from', 'to'];

  protected readonly typed = transformedValue<readonly HoursRow[], readonly HoursText[]>(
    this.value,
    {
      parse: (rows) => {
        const { value, mistakes } = readHours(rows, this.context());
        const typed = rows.flatMap(({ from, to }) => [from, to]);

        // The same hours keep their array, so that reading them again changes no value. Two
        // groups that name each other would otherwise answer each other without end.
        return {
          value: isSameRows(value, this.value()) ? this.value() : value,
          error: mistakes.map(({ message }) => typedMistake(message, ...typed)),
        };
      },
      format: (rows) => rows.map(({ from, to }) => ({ from, to })),
    },
  );

  private readonly mistakes = computed(() => readHours(this.typed(), this.context()).mistakes);

  /** The mistakes the owner has been told about: only those of fields that were left or saved. */
  private readonly revealed = linkedSignal<
    { mistakes: HoursMistake[]; attempts: number },
    RevealedKeys
  >({
    source: () => ({ mistakes: this.mistakes(), attempts: this.attempts() }),
    computation: ({ mistakes, attempts }, previous) => {
      const keys = mistakes.map(keyOf);
      const isSaveAttempt = previous !== undefined && previous.source.attempts !== attempts;

      return new Set(isSaveAttempt ? keys : keys.filter((key) => previous?.value.has(key)));
    },
  });

  protected readonly rows = computed(() =>
    this.typed().map((text, index) => {
      const from = parseTime(text.from).value;
      const to = parseTime(text.to, { isEnd: true }).value;
      const shown = this.mistakes().filter(
        (mistake) => mistake.row === index && this.revealed().has(keyOf(mistake)),
      );

      return {
        text,
        mistakes: shown,
        isNextDay: from !== null && to !== null && endsNextDay({ from, to }),
      };
    }),
  );

  /** A mistake that no row shows, such as a rule of the form about all rows. */
  protected readonly groupError = computed(
    () => this.mistake() ?? (this.mistakes().length > 0 ? null : this.shownError()),
  );

  protected readonly picker = createPicker();

  /** The field that opened the time list last. */
  private readonly openedFrom = signal<{ row: number; part: HoursPart } | null>(null);

  private readonly now = injectLocalNow();

  private readonly inputs = viewChildren<ElementRef<HTMLInputElement>>('time');

  private readonly addButton = viewChildren('addHours', { read: ElementRef<HTMLButtonElement> });

  private readonly injector = inject(Injector);

  constructor() {
    super();

    let readFor: HoursContext | null = null;

    // The form only learns of a mistake when the rows are read, so another group reads them again.
    effect(() => {
      const context = this.context();

      untracked(() => {
        if (readFor !== null && readFor !== context) {
          this.typed.set([...this.typed()]);
        }

        readFor = context;
      });
    });
  }

  focus(options?: FocusOptions): void {
    const wrong = this.mistakes()[0];
    const index = wrong ? this.inputIndex(wrong.row, wrong.part) : 0;
    const target = this.inputs()[index] ?? this.addButton()[0];

    target?.nativeElement.focus(options);
  }

  protected override typedErrors() {
    return this.typed.parseErrors();
  }

  protected mistakeOf(row: number, part: HoursPart): HoursMistake | undefined {
    return this.rows()[row].mistakes.find((mistake) => mistake.part === part);
  }

  protected isListOpen(row: number, part: HoursPart): boolean {
    const field = this.openedFrom();

    return this.picker.isOpen() && field?.row === row && field.part === part;
  }

  protected type(row: number, part: HoursPart, text: string): void {
    this.typed.set(
      this.typed().map((current, index) =>
        index === row ? { ...current, [part]: text } : current,
      ),
    );
  }

  protected leavePart(row: number, part: HoursPart): void {
    // The focus went into the time list, not away from the field.
    if (this.picker.isOpen()) {
      return;
    }

    const text = this.typed()[row]?.[part];
    const time = parseTime(text ?? '', { isEnd: part === 'to' }).value;

    if (time !== null && time !== text) {
      this.type(row, part, time);
    }

    const keys = this.mistakes()
      .filter((mistake) => !mistake.isEmpty || (mistake.row === row && mistake.part === part))
      .map(keyOf);

    this.revealed.set(new Set(keys));
    this.leave();
  }

  protected add(): void {
    if (this.isLocked()) {
      return;
    }

    this.typed.set([...this.typed(), { from: '', to: '' }]);
    this.focusAfterRender(() => this.inputs().at(-2));
  }

  protected remove(row: number): void {
    if (this.isLocked()) {
      return;
    }

    this.typed.set(this.typed().filter((_, index) => index !== row));

    // The next row, else the previous one, else "Add hours".
    const last = this.typed().length - 1;

    this.focusAfterRender(() =>
      last < 0 ? this.addButton()[0] : this.inputs()[this.inputIndex(Math.min(row, last), 'from')],
    );
  }

  protected async open(row: number, part: HoursPart, event?: Event): Promise<void> {
    event?.preventDefault();

    if (this.isPhone() || this.isLocked() || this.picker.isOpen()) {
      return;
    }

    this.openedFrom.set({ row, part });

    const input = this.inputs()[this.inputIndex(row, part)].nativeElement;
    const result = await this.picker.open((surfaces) =>
      openTimeList(surfaces, {
        label: part === 'from' ? 'From' : 'To',
        origin: input.parentElement!,
        selected: parseTime(input.value, { isEnd: part === 'to' }).value,
        now: this.now().time,
        isEnd: part === 'to',
        typeInstead: (typed) => {
          this.picker.close();
          input.focus();
          this.type(row, part, typed);
        },
      }),
    );

    if (result && 'picked' in result) {
      this.type(row, part, result.picked);
    }
  }

  private inputIndex(row: number, part: HoursPart): number {
    return row * this.parts.length + this.parts.indexOf(part);
  }

  private focusAfterRender(find: () => ElementRef<HTMLElement> | undefined): void {
    afterNextRender(() => find()?.nativeElement.focus(), { injector: this.injector });
  }
}
