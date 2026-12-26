/** The fields of the form, always in the order of D6. The sheet around them has the buttons. */
import { Component, computed, inject, input, output } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { DateField, TimeField, type DayAndTime } from '../../ui/forms';
import { textLength } from '../../ui/forms/values/text-rules';
import { Icon } from '../../ui/icon/icon';
import { Surfaces } from '../../ui/surface';
import type { Choice, PhotoAnswer, PrintedThing, WeighedAnswer } from './answers';
import type { FitResult, SpoolEffect } from './api-types';
import { FilamentLine } from './filament-line';
import { FitQuestion } from './fit-question';
import { LineEntry, savedResult } from './form-state';
import { goodsForResult, resultAfterPart } from './parts-rules';
import { PartGood, PartsQuestion } from './parts-question';
import { PhotoField } from './photo-field';
import { PrintedField } from './printed-field';
import type { ResultController } from './result-controller';
import { ResultQuestion } from './result-question';
import { chooseSpool } from './spool-choice';
import { swapNote, wasteNote } from './words';

/** At most this many spools on one print (D6, "Filament lines"). */
const MOST_LINES = 8;

const MOST_NOTE_CHARACTERS = 4000;

const NOTE_COUNTED_FROM = 3500;

@Component({
  selector: 'app-result-fields',
  imports: [
    DateField,
    FilamentLine,
    FitQuestion,
    Icon,
    PartsQuestion,
    PhotoField,
    PrintedField,
    ResultQuestion,
    TimeField,
  ],
  host: { class: 'col g16' },
  templateUrl: './result-fields.html',
})
export class ResultFields {
  readonly form = input.required<ResultController>();

  /** "Weigh a spool instead", with the spool to start with. */
  readonly weighAsked = output<string | null>();

  /** Enter in the last grams field saves. */
  readonly saveAsked = output<void>();

  private readonly api = inject(ApiClient);

  private readonly surfaces = inject(Surfaces);

  private readonly spools = createResource({
    params: () => true,
    load: () => this.api.get('/api/v1/filament'),
  });

  protected readonly state = computed(() => this.form().state());

  protected readonly facts = computed(() => this.form().context().facts);

  protected readonly isLocked = computed(
    () => this.form().form.saving() || this.form().form.noAnswer(),
  );

  protected readonly note = computed(() => {
    const answered = this.form().answers().note;

    return answered ?? this.form().context().attempt?.notes ?? '';
  });

  protected readonly noteLabel = computed(() => {
    const asksWhy = ['partly_good', 'failed', 'cancelled'].includes(this.state().result ?? '');

    return asksWhy ? 'What went wrong? (optional)' : 'Note (optional)';
  });

  protected readonly noteCount = computed(() => {
    const length = textLength(this.note());

    return length >= NOTE_COUNTED_FROM ? `${length} of ${MOST_NOTE_CHARACTERS} characters` : '';
  });

  protected readonly swap = computed(() => swapNote(this.state().lines));

  protected readonly waste = computed(() => wasteNote(this.state().lines));

  protected readonly canAddLine = computed(
    () => this.state().lines.length < MOST_LINES && !this.state().shown.spoolOnly,
  );

  protected readonly hasSeveral = computed(() => {
    const parts = this.state().parts;

    return parts.length > 1 || (parts[0]?.line.copies ?? 1) > 1;
  });

  protected readonly startModelId = computed(() => {
    const { input } = this.form().context();

    return input.use === 'log' ? (input.about?.modelId ?? null) : null;
  });

  protected readonly endedProblem = computed(() => this.form().problems()?.ended ?? null);

  protected readonly times = computed(() => {
    const answers = this.form().answers();

    return {
      started: answers.started ?? { day: null, time: null },
      ended: answers.ended ?? { day: null, time: null },
    };
  });

  protected lineError(entry: LineEntry): string | null {
    return this.form().problems()?.lines[entry.state.key] ?? null;
  }

  protected weighingError(entry: LineEntry): string | null {
    return this.form().problems()?.weighing[entry.state.key] ?? null;
  }

  protected overOf(entry: LineEntry): SpoolEffect | null {
    if (!this.form().isOverShown()) {
      return null;
    }

    const effect = this.form().preview.effect();

    return (
      effect?.spools.find(
        (one) => one.spool.spool_id === entry.state.spool?.spool_id && one.over_by_g !== null,
      ) ?? null
    );
  }

  protected choosePrinted(printed: PrintedThing): void {
    this.form().answer((current) => ({ ...current, printed }));
  }

  protected choosePhoto(photo: PhotoAnswer | undefined): void {
    this.form().answer((current) => ({ ...current, photo }));
  }

  protected chooseResult(result: Choice): void {
    const parts = this.state().parts;
    const goods = goodsForResult(
      result,
      parts.map((part) => ({ id: part.line.revision_id, copies: part.line.copies })),
      Object.fromEntries(parts.map((part) => [part.line.revision_id, part.good])),
    );

    this.form().answer((current) => ({
      ...current,
      result,
      parts: Object.fromEntries(
        Object.entries(goods).map(([id, good]) => [id, { ...current.parts[id], good }]),
      ),
    }));
  }

  protected answerPart({ revisionId, good }: PartGood): void {
    const parts = this.state().parts;
    const goods = Object.fromEntries(parts.map((part) => [part.line.revision_id, part.good]));

    goods[revisionId] = good;

    const result = resultAfterPart(
      this.state().result,
      parts.map((part) => ({ id: part.line.revision_id, copies: part.line.copies })),
      goods,
    );

    this.form().answer((current) => ({
      ...current,
      result,
      parts: {
        ...current.parts,
        ...Object.fromEntries(
          Object.entries(goods).map(([id, value]) => [id, { ...current.parts[id], good: value }]),
        ),
      },
    }));
  }

  protected chooseFit(revisionId: string, fit: FitResult): void {
    this.form().answer((current) => ({
      ...current,
      parts: { ...current.parts, [revisionId]: { ...current.parts[revisionId], fit } },
    }));
  }

  protected typeGrams(entry: LineEntry, grams: string): void {
    this.changeLine(entry, { grams, isUnknown: false });
  }

  protected chooseUnknown(entry: LineEntry, isUnknown: boolean): void {
    this.changeLine(entry, { isUnknown });
  }

  /** Typed grams of the whole print stay between "Yes" and "I don't know" only. */
  protected chooseWeighed(entry: LineEntry, weighed: WeighedAnswer): void {
    const isAfterChanged = (weighed === 'no') !== entry.state.isAfterOnly;

    this.changeLine(entry, {
      weighed,
      ...(isAfterChanged && { grams: undefined, isUnknown: undefined }),
    });
  }

  private changeLine(
    { state, source }: LineEntry,
    change: { grams?: string; isUnknown?: boolean; weighed?: WeighedAnswer },
  ): void {
    this.form().answer((current) => {
      if (!source) {
        return {
          ...current,
          added: current.added.map((line) =>
            line.id === state.key
              ? {
                  ...line,
                  grams: change.grams ?? line.grams,
                  isUnknown: change.isUnknown ?? line.isUnknown,
                }
              : line,
          ),
        };
      }

      return {
        ...current,
        lines: { ...current.lines, [source.key]: { ...current.lines[source.key], ...change } },
      };
    });
  }

  protected removeLine(key: string): void {
    this.form().answer((current) => ({
      ...current,
      added: current.added.filter((line) => line.id !== key),
    }));
  }

  protected async pickSpool(entry: LineEntry, origin: HTMLElement): Promise<void> {
    const picked = await this.askSpool(origin, entry.state.spool?.spool_id ?? null);

    if (picked === undefined) {
      return;
    }

    this.form().answer((current) => {
      if (!entry.source) {
        return {
          ...current,
          added: current.added.map((line) =>
            line.id === entry.state.key ? { ...line, spool: picked } : line,
          ),
        };
      }

      const key = entry.source.key;

      return {
        ...current,
        lines: { ...current.lines, [key]: { ...current.lines[key], spool: picked } },
      };
    });
  }

  protected async addLine(origin: HTMLElement): Promise<void> {
    const picked = await this.askSpool(origin, null);

    if (picked === undefined) {
      return;
    }

    this.form().answer((current) => ({
      ...current,
      added: [
        ...current.added,
        { id: `added-${Date.now()}`, spool: picked, grams: '', isUnknown: false },
      ],
    }));
  }

  private askSpool(origin: HTMLElement, chosen: string | null) {
    return chooseSpool(this.surfaces, {
      origin,
      rows: computed(() => this.spools.data()?.items),
      failed: computed(() => this.spools.status() === 'failed'),
      retry: () => this.spools.reload(),
      isDemoPrint: this.facts().is_demo,
      taken: this.state().lines.flatMap(({ state }) => (state.spool ? [state.spool.spool_id] : [])),
      chosen,
    });
  }

  /** The first spool that has no grams yet, else the first line. */
  protected weigh(): void {
    const lines = this.state().lines;
    const open = lines.find(({ state }) => state.spool && !state.grams) ?? lines[0];

    this.weighAsked.emit(open?.state.spool?.spool_id ?? null);
  }

  /** Enter goes to the next grams field; in the last one it saves. */
  protected goOn(event: Event, list: HTMLElement): void {
    const fields = [...list.querySelectorAll<HTMLInputElement>('input[data-grams]')];
    const next = fields[fields.indexOf(event.target as HTMLInputElement) + 1];

    event.preventDefault();

    if (next) {
      next.focus();
    } else {
      this.saveAsked.emit();
    }
  }

  protected typeNote(event: Event): void {
    if (this.isLocked()) {
      return;
    }

    const note = (event.target as HTMLTextAreaElement).value;

    this.form().answer((current) => ({ ...current, note }));
  }

  protected setTime(which: 'started' | 'ended', part: Partial<DayAndTime>): void {
    const now = this.times()[which];

    this.form().answer((current) => ({ ...current, [which]: { ...now, ...part } }));
  }

  protected readonly proposalNote = computed(() =>
    savedResult(this.form().context())?.before_the_end
      ? 'Entered by you before the print ended, check it.'
      : null,
  );
}
