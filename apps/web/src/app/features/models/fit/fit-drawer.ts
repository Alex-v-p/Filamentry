/** "Did it fit?" (M16, M18). The fields depend on the answer; changing it never clears one. */
import {
  Component,
  computed,
  effect,
  inject,
  linkedSignal,
  untracked,
  viewChild,
} from '@angular/core';
import { FormField, applyWhen, required, validate } from '@angular/forms/signals';
import { map, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { Button } from '../../../shared/ui/button/button';
import {
  ChangedElsewhereNote,
  CheckboxField,
  Choice,
  ConflictChoice,
  ConflictValues,
  CurrentRecord,
  DateField,
  EditFormDirective,
  RadioField,
  RecordGone,
  SegmentedField,
  SubmitFieldDirective,
  SubmitSummary,
  TextAreaField,
  TextField,
  createEditForm,
  dayText,
  injectLocalNow,
  lengthRule,
} from '../../../shared/ui/forms';
import { formatWhen } from '../../../shared/ui/numbers';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  SurfaceRef,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { Done, ModelSaves } from '../data/model-saves';
import type { ModelStore } from '../data/model-store';
import type { ModelDetail, Revision } from '../data/model-types';
import { revisionIn } from '../data/revision-in';
import { historyRows, resultWords } from '../history/history-values';
import { SIDES, SIDE_NAMES, Side, sideRule } from '../units/measured';
import {
  FIT_GROUPS,
  FitValues,
  Verdict,
  converted,
  dayOfPrint,
  farOff,
  firstValues,
  fitBody,
} from './fit-values';

interface Data {
  store: ModelStore;

  revisionId: string;
}

const EMPTY: FitValues = {
  verdict: null,
  tooTight: false,
  tooLoose: false,
  somethingElse: false,
  otherReason: null,
  printId: '',
  date: null,
  note: '',
  x: '',
  y: '',
  z: '',
  useNow: false,
};

const MOST_NOTE_CHARACTERS = 500;

const VERDICTS: readonly Choice<Verdict>[] = [
  { value: 'fit_confirmed', text: 'Fits' },
  { value: 'poor_fit', text: 'Poor fit' },
  { value: 'untested', text: 'Not checked' },
];

@Component({
  selector: 'app-fit-drawer',
  imports: [
    Button,
    ChangedElsewhereNote,
    CheckboxField,
    ConflictChoice,
    ConflictValues,
    DateField,
    EditFormDirective,
    FormField,
    RadioField,
    RecordGone,
    SegmentedField,
    SubmitFieldDirective,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    TextAreaField,
    TextField,
  ],
  templateUrl: './fit-drawer.html',
})
class FitDrawer {
  protected readonly surface = injectSurface<Data>();

  private readonly store = this.surface.data.store;

  private readonly modelId = this.store.modelId()!;

  private readonly revisionId = this.surface.data.revisionId;

  private readonly api = inject(ApiClient);

  private readonly saves = inject(ModelSaves);

  private readonly toasts = inject(Toasts);

  private readonly surfaces = inject(Surfaces);

  protected readonly today = injectLocalNow();

  protected readonly verdicts = VERDICTS;

  protected readonly sides = SIDES.map((key) => ({ key, label: `${SIDE_NAMES[key]} in mm` }));

  protected readonly revision = computed(() =>
    this.store.data()?.revisions.find((one) => one.id === this.revisionId),
  );

  /**
   * The first values need the prints as well, so nothing can be typed before they are there. Once
   * shown it stays, also when it was deleted elsewhere.
   */
  protected readonly shownRevision = linkedSignal<Revision | undefined, Revision | undefined>({
    source: () => (this.store.detail.data() ? this.revision() : undefined),
    computation: (revision, previous) => revision ?? previous?.value,
  });

  private readonly shownDetail = linkedSignal<ModelDetail | undefined, ModelDetail | undefined>({
    source: () => this.store.detail.data(),
    computation: (detail, previous) => detail ?? previous?.value,
  });

  protected readonly printsProblem = this.store.detail.problem;

  /** Confirmed prints of this revision, newest first. */
  private readonly prints = computed(() => {
    const detail = this.shownDetail();

    return detail
      ? historyRows(detail).filter(
          (row) =>
            row.print.attempt_id !== null &&
            row.revisions.some((revision) => revision.id === this.revisionId),
        )
      : [];
  });

  protected readonly printChoices = computed<Choice<string>[]>(() => [
    ...this.prints().map(({ print }) => ({
      value: print.attempt_id!,
      text: `${formatWhen(print.finished_at, Date.now())?.text ?? 'Date unknown'}, ${resultWords(print)}`,
    })),
    { value: '', text: 'No print' },
  ]);

  private readonly fileMm = computed<Record<Side, number> | null>(() => {
    const size = this.revision()?.size;
    const file = size?.in_file ?? size?.value;

    return file ? { x: Number(file.x), y: Number(file.y), z: Number(file.z) } : null;
  });

  protected readonly doubt = computed(() => farOff(this.form.values(), this.fileMm()));

  protected readonly form = createEditForm<FitValues, Done>({
    id: `fit-${this.surface.data.revisionId}`,
    item: { noun: 'model', id: this.surface.data.store.modelId()! },
    record: { values: EMPTY, version: 0 },
    fields: {
      verdict: {
        label: 'Result',
        noun: 'the result',
        show: (verdict) => VERDICTS.find((one) => one.value === verdict)?.text ?? 'Not chosen',
      },
      tooTight: { label: 'Too tight', noun: 'what was wrong' },
      tooLoose: { label: 'Too loose', noun: 'what was wrong' },
      somethingElse: { label: 'Something else', noun: 'what was wrong' },
      // Kept with the other reasons, and never in question.
      otherReason: { label: 'Other reason', noun: 'the reason', same: () => true },
      printId: {
        label: 'Which print did you try?',
        noun: 'the print',
        show: (id) => this.printChoices().find((one) => one.value === id)?.text ?? 'Another print',
      },
      date: {
        label: 'Tried on',
        noun: 'the date',
        show: (day) => (day ? dayText(day) : 'Unknown'),
      },
      note: { label: 'Note', noun: 'the note' },
      x: { label: 'Width', noun: 'the width' },
      y: { label: 'Depth', noun: 'the depth' },
      z: { label: 'Height', noun: 'the height' },
      useNow: {
        label: 'Use from now on',
        noun: 'the choice',
        show: (isTicked) => (isTicked ? 'Yes' : 'No'),
      },
    },
    groups: FIT_GROUPS,
    // "Not checked" shows and sends none of these fields, so a mistake in them can't stop it.
    rules: (all) => {
      required(all.verdict, { message: 'Choose a result, or choose Not checked.' });
      applyWhen(
        all,
        ({ value }) => value().verdict !== 'untested',
        (path) => {
          lengthRule(path.note, MOST_NOTE_CHARACTERS);
          sideRule(path.x, 'x');
          sideRule(path.y, 'y');
          sideRule(path.z, 'z');
          validate(path.date, ({ value }) => {
            const day = value();

            return day && day > this.today().day
              ? { kind: 'future', message: 'That’s after today. Choose today or earlier.' }
              : null;
          });
        },
      );
    },
    send: (request) =>
      this.api.put('/api/v1/library/revisions/{revision_id}/fit', {
        path: { revision_id: this.revisionId },
        body: fitBody(request.values, request.version!),
        idempotencyKey: request.idempotencyKey,
      }),
    readStored: (result) => of(result as unknown as Done),
    readCurrent: () =>
      this.api
        .get('/api/v1/catalogue/models/{model_id}/page', {
          path: { model_id: this.modelId },
        })
        .pipe(
          map((page) => {
            const revision = revisionIn(page, this.revisionId);

            return this.withOwnUseNow(this.recordOf(revision, page.revisions));
          }),
        ),
    whenClosed: {
      name: () => `the fit of revision ${this.revision()?.label ?? ''}`,
      about: 'Fit result',
      reopen: () => void openFit(this.surfaces, this.surface.data),
      saved: (done) => this.finish(done),
    },
    onSaved: (done) => {
      this.surface.close();
      this.finish(done);
    },
    onKeptOther: () => {
      this.surface.close();
      this.saves.keptOther(() => this.store.reload());
    },
  });

  protected readonly editor = viewChild<EditFormDirective>('editor');

  protected readonly unsaved = computed(() =>
    this.form.changed() && !this.form.noAnswer() ? 'You haven’t saved this result.' : null,
  );

  /** What is typed stays to copy; a save under way is waited for. */
  protected readonly isGone = computed(
    () =>
      this.form.gone() ||
      (this.isDeleted() && this.form.changed() && !this.form.saving() && !this.form.noAnswer()),
  );

  private readonly isDeleted = computed(
    () => this.store.isGone() || (!!this.store.data() && !this.revision()),
  );

  constructor() {
    this.fill();
    this.keepReasonsApart();
  }

  protected closeWithoutSaving(): void {
    this.form.discard();
    this.surface.close();
  }

  protected loadPrints(): void {
    this.store.detail.reload();
  }

  protected convert(factor: number): void {
    for (const side of SIDES) {
      const field = this.form.fields[side]();

      field.value.set(converted(field.value(), factor));
    }
  }

  /** The date follows the print that is chosen. */
  protected followPrint(printId: string | null): void {
    const chosen = this.prints().find((row) => row.print.attempt_id === printId);
    const day = chosen ? dayOfPrint(chosen.print.finished_at) : null;

    if (day) {
      this.form.fields.date().value.set(day);
    }
  }

  /**
   * "Use from now on" isn't stored: its first value only follows from the other revisions. So a
   * newer page never ticks or clears the box that the owner looked at.
   */
  private withOwnUseNow(record: CurrentRecord<FitValues>): CurrentRecord<FitValues> {
    return { ...record, values: { ...record.values, useNow: this.form.values().useNow } };
  }

  private recordOf(
    revision: Revision,
    revisions: readonly { id: string; status: string }[],
  ): CurrentRecord<FitValues> {
    const prints = this.prints().map(({ print }) => ({
      id: print.attempt_id!,
      day: dayOfPrint(print.finished_at),
    }));
    const otherFits = revisions.some((one) => one.id !== revision.id && one.status === 'fits');

    return {
      values: firstValues(revision, prints, otherFits, this.today().day),
      version: revision.version,
      changedAt: null,
    };
  }

  /** An answer of the page never replaces what is typed: `refresh` leaves changed fields alone. */
  private fill(): void {
    effect(() => {
      const revision = this.revision();
      const data = this.store.data();
      const detail = this.store.detail.data();
      const isDeleted = this.isDeleted();

      untracked(() => {
        if (isDeleted) {
          this.closeUnlessTyped();
        } else if (revision && detail) {
          const record = this.recordOf(revision, data!.revisions);

          this.form.refresh(this.form.changed() ? this.withOwnUseNow(record) : record);
        }
      });
    });
  }

  private closeUnlessTyped(): void {
    if (!this.form.changed()) {
      this.toasts.success('That revision isn’t there any more');
      this.surface.close();
    }
  }

  /** "Too tight" and "Too loose" exclude each other: the one ticked last stays. */
  private keepReasonsApart(): void {
    effect(() => {
      if (this.form.fields.tooTight().value()) {
        untracked(() => this.form.fields.tooLoose().value.set(false));
      }
    });
    effect(() => {
      if (this.form.fields.tooLoose().value()) {
        untracked(() => this.form.fields.tooTight().value.set(false));
      }
    });
  }

  private finish(done: Done): void {
    this.saves.saved(done, 'Result saved', () => this.store.reload());
  }
}

export function openFit(surfaces: Surfaces, data: Data): SurfaceRef<void> {
  return surfaces.open<FitDrawer, Data>(FitDrawer, { kind: 'drawer', title: 'Did it fit?', data });
}
