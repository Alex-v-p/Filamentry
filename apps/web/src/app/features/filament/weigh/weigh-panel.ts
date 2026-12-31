import {
  Component,
  DestroyRef,
  ElementRef,
  Injector,
  OnInit,
  afterNextRender,
  computed,
  effect,
  inject,
  input,
  output,
  runInInjectionContext,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';

import { ApiClient } from '../../../core/api/api-client';
import { randomId } from '../../../core/api/random-id';
import { Button } from '../../../shared/ui/button/button';
import {
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitFieldDirective,
  SubmitSummary,
} from '../../../shared/ui/forms';
import { Icon } from '../../../shared/ui/icon/icon';
import { OpenSurface, Surfaces } from '../../../shared/ui/surface';
import { openAddSpoolDrawer } from '../add/add-spool-drawer';
import type { SpoolRef, WeighResult } from '../data/filament-types';
import { openEmptyWeightDialog } from '../forms/empty-weight-dialog';
import { SpoolChanges } from '../forms/spool-changes';
import { PickedSpool, SpoolPicker } from '../picker/spool-picker';
import { ApplyMeasurement, UsageOffer, usageOffer } from './apply-reading';
import { SCALE_WEIGHT, readGrams } from './grams-entry';
import { UndoFilamentEntry } from './undo-entry';
import { AfterWeighing } from './weigh-after-save';
import { WeighForm, createWeighForm, emptyValues } from './weigh-form';
import { createLivePreview, previewQuery } from './weigh-preview';
import { createSpoolFacts } from './weigh-spool';
import { createWeighState } from './weigh-state';
import type { WeighPreview } from './weigh-types';
import type { Choices, PanelButton } from './weigh-view';

/** The print whose result form opened the panel (H5.12, H5.13). It isn't asked about. */
export interface WeighForPrint {
  attemptId: string;
}

export interface WeighButtonWords {
  save: string;

  cancel: string;
}

/**
 * Weighing one spool: the weight, the result, the question and the buttons (A14, H5 to H7, H17).
 * It saves by itself and doesn't navigate, so a drawer and a print's form can both hold it.
 */
@Component({
  selector: 'app-weigh-panel',
  imports: [
    Button,
    Icon,
    SpoolPicker,
    SubmitFeedbackDirective,
    SubmitFieldDirective,
    SubmitSummary,
  ],
  templateUrl: './weigh-panel.html',
  host: { class: 'block' },
})
export class WeighPanel implements OnInit {
  /** Null: the spool the server suggests. */
  readonly spoolId = input<string | null>(null);

  /** With a print there is no "Save and weigh next". */
  readonly print = input<WeighForPrint | null>(null);

  /** Null: the panel's own words. */
  readonly buttonWords = input<WeighButtonWords | null>(null);

  readonly note = input<string | null>(null);

  /** Each weighing that was stored; with "Save and weigh next" the panel stays. */
  readonly saved = output<WeighResult>();

  /** Nothing left to weigh here: close the drawer. */
  readonly finished = output<void>();

  /** The second button. The holder asks first when something was typed. */
  readonly cancelled = output<void>();

  /** For the question before closing: "You haven't saved this weight." */
  readonly unsaved = computed(() => {
    const form = this.state.form();

    return form && !this.state.isStored() && form.changed() && !form.noAnswer()
      ? 'You haven’t saved this weight.'
      : null;
  });

  private readonly api = inject(ApiClient);

  private readonly injector = inject(Injector);

  private readonly destroyRef = inject(DestroyRef);

  private readonly surfaces = inject(Surfaces);

  private readonly changes = inject(SpoolChanges);

  private readonly afterWeighing = inject(AfterWeighing);

  private readonly surface = inject(OpenSurface, { optional: true });

  private readonly weightInput = viewChild<ElementRef<HTMLInputElement>>('weightInput');

  private readonly useButton = viewChild('useButton', { read: ElementRef<HTMLButtonElement> });

  private readonly picker = viewChild(SpoolPicker);

  protected readonly state = createWeighState({
    printId: () => this.print()?.attemptId ?? null,
    words: () => this.buttonWords(),
  });

  private readonly apply = inject(ApplyMeasurement);
  private readonly undo = inject(UndoFilamentEntry);

  protected readonly offer = signal<UsageOffer | null>(null);
  protected readonly saving = signal(false);

  protected readonly feedback = new SubmitFeedback({
    revision: () => {
      const values = this.state.entered();
      return JSON.stringify([values?.spoolId, values?.weight, values?.tare, values?.when]);
    },
    issues: () => {
      const form = this.state.form();
      return form?.attempts()
        ? form.mistakes().map(({ field, message, text }) => ({
            field: field === 'weight' ? 'gross_g' : field === 'tare' ? 'tare_g' : field,
            message: message ?? text,
          }))
        : [];
    },
    problem: () => this.state.form()?.problem() ?? null,
    noAnswer: () => this.state.form()?.noAnswer() ?? false,
    checkAgain: async () => {
      await this.state.form()?.save();
    },
    submit: (tokens) => this.saveWeight(tokens),
  });

  /** The spools that were weighed since the drawer opened, for "Save and weigh next". */
  private readonly weighed: string[] = [];

  private isNextWanted = false;

  /** For an add from this panel's picker, see `SpoolAsker`. */
  private readonly askerKey = randomId();

  /** The newest change that the panel has read, or made itself. */
  private seenRevision = this.changes.revision();

  /** A surface that asks whether to discard puts its own buttons in place of these. */
  protected readonly isAsking = computed(() => this.surface?.asking() ?? false);

  constructor() {
    this.followChanges();

    effect(() => {
      const preview = this.state.preview();

      if (preview && !this.state.locked()) {
        untracked(() => this.state.answers.follow(preview));
      }
    });

    effect(() => {
      const problem = this.state.form()?.problem();

      untracked(() => {
        this.feedback.follow(problem ?? null);
        if (problem?.code === 'question_changed' && problem.context['preview']) {
          const preview = problem.context['preview'] as WeighPreview;

          this.state.live()?.replace(preview);
          this.state.answers.follow(preview);
        } else if (problem?.code === 'print_not_measured') {
          this.state.question.forget();
          this.state.form()!.fields.useForPrint().value.set(null);
          this.state.live()?.refresh();
        }
      });
    });
  }

  /**
   * Reads the spool again after a save from elsewhere, such as an empty weight whose answer came
   * after its dialog was closed. A change that arrives while the panel is locked waits until it
   * isn't, so that nothing changes under its own save.
   */
  private followChanges(): void {
    effect(() => {
      const revision = this.changes.revision();

      if (revision === this.seenRevision || this.state.locked()) {
        return;
      }

      this.seenRevision = revision;

      untracked(() => {
        this.state.spoolFacts()?.reload();
        this.state.live()?.refresh();
      });
    });
  }

  ngOnInit(): void {
    runInInjectionContext(this.injector, () => this.start());
  }

  /** The inputs are known now, so the form can carry the spool and the print in its name. */
  private start(): void {
    const printId = this.print()?.attemptId ?? null;
    const form = createWeighForm({
      id: `filament-weigh-${printId ?? this.spoolId() ?? 'suggested'}`,
      values: emptyValues(this.spoolId(), printId),
      send: (spoolId, body, idempotencyKey) =>
        this.api.post('/api/v1/filament/spools/{spool_id}/weigh-ins', {
          path: { spool_id: spoolId },
          body,
          idempotencyKey,
        }),
      spoolName: () => this.state.info()?.spool.label ?? 'this spool',
      reopen: () => this.reopen(),
      saved: (result) => this.stored(result),
      savedAfterClosing: (result) => {
        this.changes.changed();
        this.afterWeighing.tell(result, form.values().weight);
      },
    });

    this.state.form.set(form);
    this.focusWeight();

    this.state.spoolFacts.set(createSpoolFacts(() => form.values().spoolId));

    const query = computed(() => previewQuery(this.state.entered()));
    const weight = computed(() => form.values().weight);

    this.state.live.set(createLivePreview(query, weight));

    if (!form.values().spoolId) {
      this.suggest(form);
    }
  }

  private suggest(form: WeighForm): void {
    this.api.get('/api/v1/filament/weigh/next').subscribe({
      next: ({ spool }) => {
        if (spool && !form.values().spoolId) {
          form.fields.spoolId().value.set(spool.id);
        } else if (!spool) {
          afterNextRender(() => this.picker()?.focus(), { injector: this.injector });
        }
      },
      // The picker still lets the owner choose.
      error: () => undefined,
    });
  }

  private reopen(): void {
    // Loaded late, because the drawer holds this panel.
    void import('./weigh-drawer').then((module) =>
      module.openWeighDrawer(this.surfaces, { spoolId: this.spoolId() }),
    );
  }

  protected press(button: PanelButton): void {
    const worksWhileLocked = button.action === 'save' || button.action === 'cancel';

    if (this.state.locked() && !worksWhileLocked) {
      return;
    }

    switch (button.action) {
      case 'save':
      case 'next':
        if (this.state.form()?.noAnswer()) {
          // Explicit retry replays the original body and key. Check again only looks it up.
          void this.state.form()?.save();
        } else if (!this.feedback.busy()) {
          this.isNextWanted = button.action === 'next';
          void this.feedback.submit();
        }
        break;
      case 'weigh_again':
        this.state.form()!.fields.weight().value.set('');
        this.state.answers.forget();
        this.state.isChecked.set(false);
        this.focusWeight();
        break;
      case 'pick_spool':
        this.picker()?.open();
        break;
      case 'change_tare':
        this.changeEmptyWeight();
        break;
      case 'cancel':
        this.cancelled.emit();
    }
  }

  private async saveWeight(tokens: string[]): Promise<void> {
    const form = this.state.form()!;
    if (this.state.isStored() || form.saving()) {
      return;
    }

    form.fields.tare().value.set(this.state.entered()!.tare);
    if (!tokens.length) {
      // Consent is bound to the exact snapshot the server warned about.
      form.fields.seen().value.set(this.state.question.seen());
    }
    await form.save(tokens);
  }

  protected type(field: 'weight' | 'tare', event: Event): void {
    if (this.state.locked()) {
      return;
    }

    const form = this.state.form()!;

    form.fields[field]().value.set((event.target as HTMLInputElement).value);

    // Another number needs a new answer to "It's right".
    form.fields.isHeavierRight().value.set(false);

    if (field === 'weight') {
      this.carry.set(null);
      const { weight, when } = form.values();
      const { running, entered } = this.state.question.shown();
      // Replacing a selection skips the empty input event. Once the question is
      // gone its answer only belongs to the original reading.
      const grams = readGrams(weight, SCALE_WEIGHT).value;
      const replaced =
        when &&
        when.value !== 'not_sure' &&
        !running &&
        entered &&
        grams !== null &&
        grams !== readGrams(entered.weight, SCALE_WEIGHT).value;
      if (!weight.trim() || replaced) {
        this.state.answers.forget();
      }
      this.state.isChecked.set(false);
    }
  }

  protected choose(kind: Choices['kind'], value: string): void {
    if (!this.state.locked()) {
      this.state.answers.choose(kind, value);
    }
  }

  protected picked(choice: PickedSpool): void {
    if (choice.kind === 'spool') {
      this.changeSpool(choice.spool.id, choice.spool.label);
    }
  }

  protected readonly carry = signal<{ id: string; label: string; weight: string } | null>(null);
  private readonly readings = new Map<string, { weight: string; tare: string }>();
  protected carryWeight(): void {
    const previous = this.carry();
    if (previous && previous.id === this.state.values()?.spoolId && !this.state.locked()) {
      this.state.form()!.fields.weight().value.set(previous.weight);
      this.carry.set(null);
    }
  }
  private changeSpool(spoolId: string, label = 'the new spool'): void {
    // Also a list that was opened before the save.
    if (this.state.locked()) {
      return;
    }

    const fields = this.state.form()!.fields;

    const current = this.state.form()!.values();
    if (current.spoolId === spoolId) return;
    if (current.spoolId)
      this.readings.set(current.spoolId, { weight: current.weight, tare: current.tare });
    const saved = this.readings.get(spoolId);
    this.carry.set(
      !saved && current.weight && current.spoolId
        ? { weight: current.weight, id: spoolId, label }
        : null,
    );
    this.feedback.corrected('spoolId');
    fields.spoolId().value.set(spoolId);
    fields.weight().value.set(saved?.weight ?? (current.spoolId ? '' : current.weight));
    fields.tare().value.set(saved?.tare ?? '');
    this.state.answers.forget();
  }

  protected addSpool(name: string): void {
    if (this.state.locked()) {
      return;
    }

    openAddSpoolDrawer(this.surfaces, {
      name,
      asker: {
        key: this.askerKey,
        isOpen: () => !this.destroyRef.destroyed,
        take: (added) => this.changeSpool(added.spoolId),
      },
    });
  }

  protected async changeEmptyWeight(origin?: HTMLElement): Promise<void> {
    const spoolId = this.state.values()?.spoolId;

    if (!spoolId || this.state.locked()) {
      return;
    }

    const changed = await openEmptyWeightDialog(this.surfaces, { spoolId, origin }).closed;

    if (changed) {
      // The one from the dialog counts, not what was typed here before.
      this.state.form()!.fields.tare().value.set('');
      this.state.spoolFacts()?.reload();
      this.state.live()?.refresh();
    }
  }

  private stored(result: WeighResult): void {
    const typed = this.state.form()!.values().weight;

    this.readings.delete(result.spool.id);
    this.carry.set(null);
    this.state.isStored.set(true);
    this.weighed.push(result.spool.id);
    this.changes.changed();

    // Its own save is no news. What waited from elsewhere is read anyway: after a save the panel
    // closes, or reads the next spool from the start.
    this.seenRevision = this.changes.revision();
    this.saved.emit(result);

    const offer = usageOffer(result);
    if (offer) {
      this.offer.set(offer);
      afterNextRender(() => this.useButton()?.nativeElement.focus(), { injector: this.injector });
    } else if (this.isNextWanted) {
      this.goOnToNext(result, typed);
    } else {
      this.afterWeighing.tell(result, typed);
      this.finished.emit();
    }
  }

  protected afterOffer(offer: UsageOffer): void {
    if (this.isNextWanted) {
      this.offer.set(null);
      this.goOnToNext(offer.result, this.state.form()!.values().weight);
    } else this.finished.emit();
  }

  protected async use(offer: UsageOffer): Promise<void> {
    if (this.saving()) {
      return;
    }

    this.saving.set(true);
    const outcome = await this.apply.use(offer);
    this.saving.set(false);

    if (outcome !== 'refused') {
      this.afterOffer(offer);
    }
  }

  protected undoWeight({ result }: UsageOffer): void {
    this.undo.run(`undoing the weighing of ${result.spool.label}`, result.event_id);
    this.finished.emit();
  }

  private goOnToNext(result: WeighResult, typed: string): void {
    let isTold = false;

    this.afterWeighing
      .next(result, typed, this.weighed)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (spool) => {
          isTold = true;
          this.showNext(spool);
        },
        // The drawer was closed first: there is no next spool to name, but the message stays due.
        complete: () => {
          if (!isTold) {
            this.afterWeighing.tell(result, typed);
          }
        },
      });
  }

  private showNext(spool: SpoolRef | null): void {
    if (!spool) {
      this.finished.emit();
      return;
    }

    this.isNextWanted = false;
    this.state.form()!.load({ values: emptyValues(spool.id, null), version: null });
    this.state.question.forget();
    this.state.isStored.set(false);
    this.state.isChecked.set(false);
    this.focusWeight();
  }

  private focusWeight(): void {
    afterNextRender(() => this.weightInput()?.nativeElement.focus(), { injector: this.injector });
  }
}
