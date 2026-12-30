/** The fields of the form, always in the order of D6. The sheet around them has the buttons. */
import {
  Component,
  DestroyRef,
  computed,
  inject,
  input,
  output,
  signal,
  viewChild,
} from '@angular/core';

import { randomId } from '../../../core/api/random-id';
import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { SubmitFieldDirective } from '../../ui/forms';
import { FORM_CHECKS, FormChecks } from '../../ui/forms/fields/field-base';
import { SUBMIT_HOST } from '../../ui/forms/form/submit-feedback';
import { textLength } from '../../ui/forms/values/text-rules';
import { Icon } from '../../ui/icon/icon';
import { Surfaces } from '../../ui/surface';
import type { AddedLine, Choice, LineAnswer, PrintedThing, WeighedAnswer } from './answers';
import type { FitResult, SpoolEffect } from './api-types';
import { FilamentLine } from './filament-line';
import { FitQuestion } from './fit-question';
import { LineEntry, savedResult } from './form-state';
import { resultAfterPart } from './parts-rules';
import { PartGood, PartsQuestion } from './parts-question';
import { PhotoField } from './photo-field';
import { shownMoment } from './print-times';
import { PrintedField } from './printed-field';
import type { ResultController } from './result-controller';
import { ResultQuestion } from './result-question';
import { formLineKeys, stayOf, weighingKey } from './line-values';
import { chooseSpool } from './spool-choice';
import { ChangedMoment, PrintMoments, TimesFields } from './times-fields';
import { leftOutSentence, swapNote, wasteNote } from './words';

const MOST_LINES = 64;

const MOST_NOTE_CHARACTERS = 4000;

const NOTE_COUNTED_FROM = 3500;

@Component({
  selector: 'app-result-fields',
  imports: [
    FilamentLine,
    FitQuestion,
    Icon,
    PartsQuestion,
    PhotoField,
    PrintedField,
    ResultQuestion,
    SubmitFieldDirective,
    TimesFields,
  ],
  // For the date and time fields, which show their mistakes and lock by themselves.
  providers: [{ provide: FORM_CHECKS, useExisting: ResultFields }],
  host: { class: 'col g16' },
  templateUrl: './result-fields.html',
})
export class ResultFields implements FormChecks {
  readonly form = input.required<ResultController>();

  /** "Weigh a spool instead", with the spool to start with. */
  readonly weighAsked = output<string | null>();

  /** Enter in the last grams field saves. */
  readonly saveAsked = output<void>();

  private readonly api = inject(ApiClient);

  private readonly destroy = inject(DestroyRef);
  readonly printed = viewChild(PrintedField);
  private readonly surfaces = inject(Surfaces);

  private readonly submission = inject(SUBMIT_HOST, { optional: true });

  private readonly spools = createResource({
    params: () => true,
    load: () => this.api.get('/api/v1/filament'),
  });

  protected readonly state = computed(() => this.form().state());

  protected readonly facts = computed(() => this.form().context().facts);

  readonly attempts = computed(() => this.form().attempts());

  readonly locked = computed(() => this.form().isLocked());

  protected readonly isLocked = this.locked;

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

  protected readonly leftOver = computed(() => this.state().leftOver.map(leftOutSentence));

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

  protected readonly times = computed<PrintMoments>(() => {
    const context = this.form().context();
    const answers = this.form().answers();

    return {
      started: shownMoment(context, answers, 'started'),
      ended: shownMoment(context, answers, 'ended'),
    };
  });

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
    this.submission?.feedback()?.corrected('name');
    this.form().answer((current) => ({ ...current, printed }));
  }

  protected useCameraPicture(): void {
    this.form().answer((current) => ({ ...current, photo: { kind: 'camera' } }));
  }

  protected chooseResult(result: Choice): void {
    this.submission?.feedback()?.corrected('result');
    this.form().chooseResult(result);
  }

  protected answerPart({ revisionId, good, typed }: PartGood): void {
    this.submission?.feedback()?.corrected('contents');
    const { parts, result: before } = this.state();
    const goods = Object.fromEntries(parts.map((part) => [part.line.revision_id, part.good]));

    goods[revisionId] = good;

    const result = resultAfterPart(
      before,
      parts.map((part) => ({ id: part.line.revision_id, copies: part.line.copies })),
      goods,
    );

    this.form().answer((current) => ({
      ...current,
      result,
      parts: {
        ...current.parts,
        ...Object.fromEntries(
          Object.entries(goods)
            .filter(([id]) => id === revisionId || result !== before)
            .map(([id, value]) => [
              id,
              { ...current.parts[id], good: value, ...(id === revisionId && { typed }) },
            ]),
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
    this.changeAmount(entry, { grams, isUnknown: false });
  }

  protected chooseUnknown(entry: LineEntry, isUnknown: boolean): void {
    this.submission?.feedback()?.corrected(`lines.${entry.state.lineId ?? entry.state.key}.grams`);
    this.changeAmount(entry, { isUnknown });
  }

  protected focusTime(more: HTMLDetailsElement): void {
    more.querySelector<HTMLInputElement>('app-times-fields input')?.focus();
  }

  /** Typed grams of the whole print fill the field for "Yes" and "I don't know" only. */
  protected chooseWeighed(entry: LineEntry, answer: WeighedAnswer): void {
    const { state } = entry;

    if (!state.question) {
      return;
    }

    const line = this.answerOf(entry);
    const prior = line?.amount;
    const alternate = line?.otherAmount;
    const after = answer === 'no' ? weighingKey(state.question) : null;
    // Keep independent entries for the whole and the part. A measured whole can
    // fill an empty field while the typed part stays available if No is restored.
    const restore = alternate && alternate.after === after;
    const measured =
      answer === 'yes' && state.question.first_part_g !== null && prior?.after != null;
    this.changeLine(entry, {
      weighed: { answer, weighedAt: weighingKey(state.question) },
      ...(restore || measured
        ? { amount: restore ? alternate : undefined, otherAmount: prior }
        : {}),
    });
  }

  private changeAmount(entry: LineEntry, change: { grams?: string; isUnknown: boolean }): void {
    const { state, source } = entry;
    const asked = state.question ? weighingKey(state.question) : null;
    const after = state.isAfterOnly ? asked : null;
    const stay = source ? stayOf(source.server) : null;
    const before = this.answerOf(entry)?.amount;

    if (change.grams !== undefined) {
      this.changeLine(entry, {
        ...(before && before.after !== after ? { otherAmount: before } : {}),
        amount: { ...change, after, asked, stay, whole: state.retainedTotal },
      });
      return;
    }

    // Grams that stand under the field stay there until something is typed.
    if (state.leftOut && before?.grams !== undefined) {
      const amount = { ...before, isUnknown: change.isUnknown, unknownAfter: after };

      this.changeLine(entry, { amount });
      return;
    }

    // What was typed about something else doesn't come back with "Don't know yet" either.
    const kept = before?.after === after ? before : undefined;
    const amount = {
      ...kept,
      ...change,
      after,
      whole: state.retainedTotal,
      unknownAfter: undefined,
    };

    this.changeLine(entry, { amount: { ...amount, stay } });
  }

  private answerOf({ state }: LineEntry): LineAnswer | undefined {
    const { lines, added } = this.form().answers();
    return state.isAdded ? added.find((line) => line.id === state.key) : lines[state.key];
  }

  private changeLine({ state }: LineEntry, change: LineAnswer): void {
    const { key, isAdded } = state;
    const spool = change.spool !== undefined ? change.spool : state.spool;
    const of = {
      label: spool?.label ?? 'Unknown spool',
      lines: formLineKeys(this.facts().lines),
    };

    this.form().answer((current) =>
      isAdded
        ? {
            ...current,
            added: current.added.map((line) =>
              line.id === key ? { ...line, ...change, spool, of } : line,
            ),
          }
        : {
            ...current,
            lines: {
              ...current.lines,
              [key]: {
                ...current.lines[key],
                lineId: state.lineId ?? randomId(),
                ...change,
                of,
              },
            },
          },
    );
  }

  protected discardEarlier(index: number): void {
    this.form().answer((current) => ({
      ...current,
      kept: current.kept?.filter((_, i) => i !== index),
    }));
  }

  protected readonly removed = signal<AddedLine | undefined>(undefined);

  protected restore(line: AddedLine): void {
    this.form().answer((current) => ({ ...current, added: [...current.added, line] }));
    this.removed.set(undefined);
  }
  protected channel(entry: LineEntry, value: string): void {
    this.changeLine(entry, { channel: value ? Number(value) : null });
  }
  protected removeLine(key: string): void {
    this.removed.set(
      this.form()
        .answers()
        .added.find((line) => line.id === key),
    );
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

    this.changeLine(entry, { spool: picked });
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
        {
          id: randomId(),
          spool: picked,
          of: { label: picked?.label ?? 'Unknown spool', lines: formLineKeys(this.facts().lines) },
        },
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
      chosen,
      add: async () => {
        const { openAddSpoolDrawer } =
          await import('../../../features/filament/add/add-spool-drawer');
        if (this.destroy.destroyed) return;
        const added = await openAddSpoolDrawer(this.surfaces, {
          name: '',
          asker: {
            key: randomId(),
            includeSpool: true,
            isOpen: () => !this.destroy.destroyed,
            take: () => this.spools.reload(),
          },
        }).closed;
        const spool = added?.spool;
        if (!spool || this.destroy.destroyed) return;
        return {
          spool_id: spool.id,
          label: spool.label,
          code: spool.code,
          material: spool.material,
          colour_name: spool.colour_name,
          colour_hex: spool.colour_hex,
        };
      },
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

  protected changeTime({ which, moment }: ChangedMoment): void {
    this.form().answer((current) => ({ ...current, [which]: moment }));
  }

  protected readonly proposalNote = computed(() =>
    savedResult(this.form().context())?.before_the_end
      ? 'Entered by you before the print ended, check it.'
      : null,
  );
}
