/** "Correct the amount" (H18.6, H18.16 to H18.18, H18.20) and "Enter a rough amount" (H18.13). */
import { Component, computed, effect, inject, signal, untracked, viewChild } from '@angular/core';
import { FormField, applyWhen, disabled, validate } from '@angular/forms/signals';
import { Router } from '@angular/router';
import { Observable, map, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { Button } from '../../../shared/ui/button/button';
import {
  EditFormDirective,
  FieldRefusals,
  GramsField,
  RadioField,
  SaveProblem,
  TextAreaField,
  createEditForm,
} from '../../../shared/ui/forms';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  SurfaceRef,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { filamentLinks } from '../data/filament-links';
import { onSpoolText, roundedGrams } from '../text/amount-text';
import {
  CorrectionValues,
  WeighPreview,
  buttonText,
  effectText,
  gramsLabel,
  isNewAmount,
  kindChoices,
  tooMuchText,
  whenChoices,
} from './correction';
import { exactGrams, isLess } from './preview-grams';
import { createPrintQuestion } from './print-question';
import { SpoolChanges, SpoolEntry } from './spool-changes';

type WeighResult = components['schemas']['WeighResult'];

type SpoolView = components['schemas']['SpoolView'];

export interface CorrectAmountData {
  spoolId: string;

  /** 'rough': the spool has no amount yet. */
  mode: 'correct' | 'rough';
}

type Saved = { kind: 'weighing'; result: WeighResult } | { kind: 'change'; spool: SpoolView };

const LARGEST_GRAMS = '9999';

const LONGEST_NOTE = 200;

@Component({
  selector: 'app-correct-amount-dialog',
  imports: [
    Button,
    EditFormDirective,
    FormField,
    GramsField,
    RadioField,
    SaveProblem,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    TextAreaField,
  ],
  template: `
    <app-surface-frame [heading]="heading()" [unsaved]="unsaved()">
      @if (page.data(); as spool) {
        <form class="col g16" #editor="appEditForm" [appEditForm]="form">
          @if (!isRough) {
            <app-radio-field
              label="What happened?"
              [choices]="choices()"
              [formField]="form.fields.kind"
            />
          }

          <app-grams-field
            [label]="gramsFieldLabel()"
            [formField]="form.fields.grams"
            [hint]="
              isRough ? 'Marked as rough. Plans may use it, and ask you to weigh it first.' : ''
            "
          />

          @if (effect(); as text) {
            <p class="s" role="status">{{ text }}</p>
          }

          @if (printInQuestion(); as print) {
            <app-radio-field
              [label]="print.name + ' is printing from it. When was this right?'"
              [choices]="answers(print.can_have_ended)"
              [formField]="form.fields.when"
            />
          }

          @if (!isRough) {
            <app-text-area-field label="Note" optional [formField]="form.fields.note" />
          }

          <app-save-problem [form]="form" [what]="label()" />

          @if (isTooMuch()) {
            <button type="button" class="btn sm self-start" (click)="weighInstead()">
              Weigh instead
            </button>
          }
        </form>
      }

      @if (page.data()) {
        <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">
          {{ form.noAnswer() ? 'Close' : 'Cancel' }}
        </button>
      }

      @if (page.data()) {
        <button
          surfaceMain
          appButton
          kind="primary"
          busyText="Saving"
          [saving]="form.saving()"
          (click)="editorForm()!.save()"
        >
          {{ saveText() }}
        </button>
      }

      @if (!page.data() && page.problem(); as problem) {
        <p role="alert">{{ problem.detail }}</p>

        <button type="button" class="btn sm self-start" (click)="page.reload()">Try again</button>
      } @else if (!page.data()) {
        <p class="s m" role="status">Loading</p>
      }
    </app-surface-frame>
  `,
})
export class CorrectAmountDialog {
  private readonly api = inject(ApiClient);

  private readonly changes = inject(SpoolChanges);

  private readonly surfaces = inject(Surfaces);

  private readonly router = inject(Router);

  protected readonly surface = injectSurface<CorrectAmountData>();

  private readonly spoolId = this.surface.data.spoolId;

  protected readonly editorForm = viewChild<EditFormDirective>('editor');

  protected readonly isRough = this.surface.data.mode === 'rough';

  protected readonly page = createResource({
    params: () => this.spoolId,
    load: (id) => this.api.get('/api/v1/filament/spools/{spool_id}', { path: { spool_id: id } }),
  });

  protected readonly label = computed(() => this.page.data()?.spool.label ?? 'this spool');

  protected readonly heading = computed(() =>
    this.isRough ? `How much is on ${this.label()}?` : 'Correct the amount',
  );

  protected readonly choices = computed(() => kindChoices(this.page.data()));

  private readonly question = createPrintQuestion(() => this.form.fields.when().value.set(null));

  protected readonly printInQuestion = this.question.print;

  protected readonly form = createEditForm<CorrectionValues, Saved>({
    id: `${this.surface.data.mode}-amount-${this.surface.data.spoolId}`,
    record: {
      values: { kind: this.isRough ? 'rough' : null, grams: null, note: '', when: null },
      version: null,
    },
    fields: {
      kind: { label: 'What happened?', noun: 'what happened' },
      grams: { label: 'Grams', noun: 'the amount' },
      note: { label: 'Note', noun: 'the note' },
      when: { label: 'When was this right?', noun: 'your answer' },
    },
    rules: (path) => {
      validate(path.kind, ({ value }) =>
        value() === null ? { kind: 'required', message: 'Choose what to do first' } : null,
      );

      validate(path.grams, ({ value, valueOf }) => {
        const grams = value();
        const kind = valueOf(path.kind);
        const page = this.page.data();

        if (grams === null) {
          return { kind: 'required', message: 'Enter the weight.' };
        }

        if (isLess(LARGEST_GRAMS, grams)) {
          return { kind: 'range', message: 'Enter at most 9,999 g.' };
        }

        const tooMuch = kind === 'disposal' && page ? tooMuchText(page, grams) : null;

        return tooMuch ? { kind: 'range', message: tooMuch } : null;
      });

      validate(path.note, ({ value }) =>
        [...value()].length > LONGEST_NOTE
          ? { kind: 'length', message: `A note has at most ${LONGEST_NOTE} characters.` }
          : null,
      );

      applyWhen(
        path.when,
        () => this.printInQuestion() !== null,
        (when) =>
          validate(when, ({ value }) =>
            value() === null ? { kind: 'required', message: 'Choose what to do first' } : null,
          ),
      );

      disabled(path.when, () => this.printInQuestion() === null);
    },
    send: (request) => this.send(request.values, request.idempotencyKey),
    readStored: () =>
      this.api
        .get('/api/v1/spools/{spool_id}', { path: { spool_id: this.spoolId } })
        .pipe(map((spool): Saved => ({ kind: 'change', spool }))),
    explain: (problem): FieldRefusals<CorrectionValues> | null =>
      problem.code === 'more_than_left' && this.page.data()
        ? {
            grams: {
              message: tooMuchText(this.page.data()!, this.form.values().grams) ?? problem.detail,
            },
          }
        : null,
    whenClosed: {
      name: () => `the amount of ${this.label()}`,
      about: 'Amount of a spool',
      reopen: () => void openCorrectAmountDialog(this.surfaces, this.surface.data),
      saved: () => this.changes.changed(),
    },
    onSaved: (saved) => this.finish(saved),
  });

  private readonly previewed = computed(() => {
    const { kind, grams, when } = this.form.values();

    if (!isNewAmount(kind) || grams === null || isLess(LARGEST_GRAMS, grams)) {
      return undefined;
    }

    // An answer is about one print; the server asks again when another one is printing now.
    const seenAttemptId = this.printInQuestion()?.attempt_id ?? null;

    return { grams, when, seenAttemptId, isCorrection: kind === 'correction' };
  });

  protected readonly preview = createResource({
    params: () => this.previewed(),
    load: ({ grams, when, seenAttemptId, isCorrection }) =>
      this.api.post('/api/v1/filament/spools/{spool_id}/weigh-ins/preview', {
        path: { spool_id: this.spoolId },
        body: {
          stated_net_g: grams,
          corrects_amount: isCorrection,
          when,
          seen_attempt_id: seenAttemptId,
          seen_attempt_ids: [],
          heavier_is_right: false,
        },
      }),
  });

  protected readonly effect = computed(() => {
    const page = this.page.data();

    return page && this.previewed() !== null
      ? effectText(this.form.values(), page, this.preview.data())
      : null;
  });

  protected readonly gramsFieldLabel = computed(() => gramsLabel(this.form.values().kind));

  protected readonly saveText = computed(() => buttonText(this.form.values()));

  protected readonly isTooMuch = computed(() => {
    const { kind, grams } = this.form.values();
    const page = this.page.data();

    return kind === 'disposal' && !!page && tooMuchText(page, grams) !== null;
  });

  protected readonly unsaved = computed(() => {
    if (!this.form.changed() || this.form.noAnswer()) {
      return null;
    }

    return this.isRough ? 'You haven’t saved this amount.' : 'You haven’t saved this correction.';
  });

  protected readonly answers = whenChoices;

  constructor() {
    effect(() => {
      const preview = this.preview.data();

      untracked(() => this.takeQuestion(preview));
    });

    // Refused because another question applies by now; the refusal carries the new one.
    effect(() => {
      const problem = this.form.problem();

      if (problem?.code === 'question_changed') {
        untracked(() => {
          this.takeQuestion(problem.context['preview'] as WeighPreview | undefined);
          this.preview.reload();
        });
      }
    });

    // Threw away and added don't ask, so an answer given before doesn't stay behind.
    effect(() => {
      if (!isNewAmount(this.form.values().kind)) {
        untracked(() => this.question.ask(null));
      }
    });
  }

  private takeQuestion(preview: WeighPreview | undefined): void {
    if (preview?.question === 'print_running' && isNewAmount(this.form.values().kind)) {
      this.question.ask(preview.prints[0] ?? null);
    }
  }

  protected weighInstead(): void {
    const link = filamentLinks.weigh(this.spoolId);

    this.surface.close();
    void this.router.navigate([link.path], { queryParams: link.query });
  }

  private send(values: CorrectionValues, idempotencyKey: string): Observable<Saved> {
    const { kind, grams, note, when } = values;
    const path = { spool_id: this.spoolId };

    if (kind === 'disposal' || kind === 'receipt') {
      return this.api
        .post('/api/v1/spools/{spool_id}/adjustments', {
          path,
          body: { kind, grams: grams!, reason: note.trim() },
          idempotencyKey,
        })
        .pipe(map((spool): Saved => ({ kind: 'change', spool })));
    }

    const preview = this.preview.data();
    const print = this.printInQuestion();

    return this.api
      .post('/api/v1/filament/spools/{spool_id}/weigh-ins', {
        path,
        body: {
          stated_net_g: grams!,
          corrects_amount: kind === 'correction',
          note: note.trim() || null,
          when,
          seen_question: print ? 'print_running' : (preview?.question ?? null),
          seen_attempt_id: print?.attempt_id ?? null,
          seen_attempt_ids: preview?.prints.map((one) => one.attempt_id) ?? [],
          // A typed number is what the owner means, so a heavier one needs no second question.
          heavier_is_right: true,
        },
        idempotencyKey,
      })
      .pipe(map((result): Saved => ({ kind: 'weighing', result })));
  }

  private finish(saved: Saved): void {
    const { kind, grams, when } = this.form.values();
    const label = this.label();
    let text = `${label} saved`;
    let entries: SpoolEntry[] = ['ledger.adjusted', 'spool.amount_estimated', 'spool.weighed'];
    // A new amount names its own entry; thrown away and added have to be looked up.
    const eventId = saved.kind === 'weighing' ? saved.result.event_id : undefined;

    if (saved.kind === 'change' && kind === 'disposal') {
      const left = saved.spool.net_g;
      const rest = left === null ? '' : `, ${roundedGrams(left, 'onSpool')} left`;

      text = `${exactGrams(grams)} taken off ${label}${rest}`;
      entries = ['ledger.adjusted'];
    } else if (saved.kind === 'weighing' && saved.result.not_counted) {
      const amount = onSpoolText(saved.result.after).replace('At most', 'at most');

      text = `${label}: ${amount}. This weighing isn’t counted`;
    } else if (saved.kind === 'weighing' && kind === 'correction' && when !== 'after_start') {
      text = `${label} set to ${exactGrams(grams)}, rough`;
    }

    this.changes.changed();
    this.surface.close();
    void this.changes.announce(text, this.spoolId, entries, eventId);
  }
}

export function openCorrectAmountDialog(
  surfaces: Surfaces,
  data: CorrectAmountData,
): SurfaceRef<void> {
  return surfaces.open<CorrectAmountDialog, CorrectAmountData>(CorrectAmountDialog, {
    kind: 'dialog',
    title: 'Correct the amount',
    data,
  });
}
