/** "Correct the amount" (H18.6, H18.16 to H18.18, H18.20) and "Enter a rough amount" (H18.13). */
import { DOCUMENT } from '@angular/common';
import {
  Component,
  ElementRef,
  afterRenderEffect,
  computed,
  effect,
  inject,
  untracked,
  viewChild,
} from '@angular/core';
import { FormField, disabled, validate } from '@angular/forms/signals';
import { Router } from '@angular/router';
import { Observable, map } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Button } from '../../../shared/ui/button/button';
import {
  EditFormDirective,
  FieldRefusals,
  RadioField,
  SubmitFieldDirective,
  SubmitSummary,
  TextAreaField,
  createEditForm,
} from '../../../shared/ui/forms';
import { SpoolGramsField } from './spool-grams-field';
import {
  MovesFocusOn,
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  SurfaceRef,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { READING_ONLY } from '../weigh/weigh-form';
import { filamentLinks } from '../data/filament-links';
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
import { Saved, savedChange, sendCorrection } from './correction-save';
import { createPrintQuestion } from './print-question';
import { SpoolChanges } from './spool-changes';
import { isLess } from '../text/compare-grams';

export interface CorrectAmountData {
  spoolId: string;

  /** 'rough': the spool has no amount yet. */
  mode: 'correct' | 'rough';
}

const LARGEST_GRAMS = '9999';

const LONGEST_NOTE = 200;

@Component({
  selector: 'app-correct-amount-dialog',
  imports: [
    Button,
    EditFormDirective,
    FormField,
    SpoolGramsField,
    MovesFocusOn,
    RadioField,
    SubmitFieldDirective,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    TextAreaField,
  ],
  template: `
    <app-surface-frame [heading]="heading()" [unsaved]="unsaved()">
      @if (page.data(); as spool) {
        <form class="col g16" #fields #editor="appEditForm" [appEditForm]="form">
          @if (!isRough) {
            <app-radio-field
              appSubmitField="kind"
              label="What happened?"
              [choices]="choices()"
              [formField]="form.fields.kind"
            />
          }

          <app-spool-grams-field
            appSubmitField="grams"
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
            @if (!form.values().when) {
              <p class="s m">Timing uncertain. This amount won’t change stock.</p>
            }
            <app-radio-field
              appSubmitField="when"
              [label]="print.name + ' is printing from it. When was this right?'"
              [choices]="answers(print.can_have_ended)"
              [formField]="form.fields.when"
            />
          }

          @if (!isRough) {
            <app-text-area-field
              appSubmitField="note"
              label="Note"
              optional
              [formField]="form.fields.note"
            />
          }

          @if (isTooMuch()) {
            <button type="button" class="btn sm self-start" (click)="weighInstead()">
              Weigh instead
            </button>
          }
        </form>
      }

      @if (editorForm(); as editor) {
        <app-submit-summary surfaceNote [feedback]="editor.submission" />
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

        <button type="button" class="btn sm self-start" appMovesFocusOn (click)="page.reload()">
          Try again
        </button>
      } @else if (!page.data()) {
        <p class="s m" role="status">Loading</p>
      }
    </app-surface-frame>
  `,
})
export class CorrectAmountDialog {
  private readonly document = inject(DOCUMENT);

  private readonly fields = viewChild<ElementRef<HTMLFormElement>>('fields');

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

  private readonly question = createPrintQuestion(() => this.clearAnswer());

  protected readonly printInQuestion = this.question.print;

  protected readonly form = createEditForm<CorrectionValues, Saved>({
    id: `${this.surface.data.mode}-amount-${this.surface.data.spoolId}`,
    record: {
      values: {
        kind: this.isRough ? 'rough' : null,
        grams: null,
        note: '',
        when: null,
        answeredPrint: null,
      },
      version: null,
    },
    fields: {
      kind: { label: 'What happened?', noun: 'what happened' },
      grams: { label: 'Grams', noun: 'the amount' },
      note: { label: 'Note', noun: 'the note' },
      when: { label: 'When was this right?', noun: 'your answer' },
      answeredPrint: { label: 'Print', noun: 'your answer' },
    },
    rules: (path) => {
      validate(path.kind, ({ value }) =>
        value() === null
          ? { kind: 'required', message: 'Choose what happened to the filament.' }
          : null,
      );

      validate(path.grams, ({ value, valueOf }) => {
        const grams = value();
        const kind = valueOf(path.kind);
        const page = this.page.data();

        if (grams === null) {
          return { kind: 'required', message: 'Enter the amount in grams.' };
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

      disabled(path.when, () => this.printInQuestion() === null);
    },
    send: (request): Observable<Saved> =>
      sendCorrection(this.api, this.spoolId, request, {
        preview: this.preview.data(),
        print: this.printInQuestion(),
      }),
    readStored: (stored) => {
      // Both kinds of save named their entry, which the spool alone doesn't.
      const eventId = (stored as { event_id?: string } | null)?.event_id;

      return this.api
        .get('/api/v1/spools/{spool_id}', { path: { spool_id: this.spoolId } })
        .pipe(map((spool): Saved => ({ kind: 'change', spool: { ...spool, event_id: eventId } })));
    },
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

    // Without the print on screen, as in a reopened form, an answer is left out, so that the
    // question comes back and can be seen.
    return {
      grams,
      when: seenAttemptId === null ? null : when,
      seenAttemptId,
      isCorrection: kind === 'correction',
    };
  });

  protected readonly preview = createResource({
    params: () => this.previewed(),
    load: ({ grams, when, seenAttemptId, isCorrection }) =>
      this.api.post('/api/v1/filament/spools/{spool_id}/weigh-ins/preview', {
        path: { spool_id: this.spoolId },
        body: {
          ...READING_ONLY,
          stated_net_g: grams,
          corrects_amount: isCorrection,
          when,
          seen_attempt_id: seenAttemptId,
          seen_attempt_ids: [],
          heavier_is_right: false,
        },
      }),
  });

  /** Filament thrown away or added that can be saved, to be previewed. */
  private readonly adjusted = computed(() => {
    const { kind, grams } = this.form.values();

    if ((kind !== 'disposal' && kind !== 'receipt') || grams === null) {
      return undefined;
    }

    return isLess(LARGEST_GRAMS, grams) || this.isTooMuch() ? undefined : { kind, grams };
  });

  protected readonly adjustment = createResource({
    params: () => this.adjusted(),
    load: (query) =>
      this.api.get('/api/v1/filament/spools/{spool_id}/adjustments/preview', {
        path: { spool_id: this.spoolId },
        query,
      }),
  });

  protected readonly effect = computed(() => {
    const page = this.page.data();

    return page
      ? effectText(this.form.values(), page, this.preview.data(), this.adjustment.data())
      : null;
  });

  protected readonly gramsFieldLabel = computed(() => gramsLabel(this.form.values().kind));

  protected readonly saveText = computed(() => {
    const values = this.form.values();
    return buttonText({
      ...values,
      when: values.when ?? (this.printInQuestion() ? 'not_sure' : null),
    });
  });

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
    afterRenderEffect(() => {
      const fields = this.fields()?.nativeElement;
      const title = fields?.closest('app-surface-frame')?.querySelector('[data-surface-title]');

      if (title && this.document.activeElement === title) {
        fields?.querySelector<HTMLElement>('input:not([disabled]):not([type="hidden"])')?.focus();
      }
    });

    effect(() => {
      const preview = this.preview.data();

      untracked(() => this.takeQuestion(preview));
    });

    // Remembers which print a new answer is about.
    effect(() => {
      const { when, answeredPrint } = this.form.values();
      const print = this.printInQuestion();

      if (when !== null && answeredPrint === null && print) {
        untracked(() => this.form.fields.answeredPrint().value.set(print.attempt_id));
      }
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
    const { kind, answeredPrint } = this.form.values();

    if (!preview || !isNewAmount(kind)) {
      return;
    }

    if (preview.question === 'print_running') {
      const print = preview.prints[0] ?? null;

      if (answeredPrint !== null && answeredPrint !== print?.attempt_id) {
        this.clearAnswer();
      }

      this.question.ask(print);
    } else if (this.printInQuestion() === null && !this.form.noAnswer()) {
      // Nothing is printing from it any more, so a kept answer says nothing.
      this.clearAnswer();
    }
  }

  private clearAnswer(): void {
    this.form.fields.when().value.set(null);
    this.form.fields.answeredPrint().value.set(null);
  }

  protected weighInstead(): void {
    const link = filamentLinks.weigh(this.spoolId);

    this.surface.close();
    void this.router.navigate([link.path], { queryParams: link.query });
  }

  private finish(saved: Saved): void {
    const { text, eventId } = savedChange(saved, this.form.values(), this.label());

    this.changes.changed();
    this.surface.close();
    this.changes.announce(text, eventId);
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
