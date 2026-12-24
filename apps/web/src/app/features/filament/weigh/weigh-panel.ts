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
import { Button } from '../../../shared/ui/button/button';
import { SaveProblem } from '../../../shared/ui/forms';
import { Icon } from '../../../shared/ui/icon/icon';
import { OpenSurface, Surfaces } from '../../../shared/ui/surface';
import { openAddSpoolDrawer } from '../add/add-spool-drawer';
import { FilamentStore } from '../data/filament-store';
import type { SpoolRef, WeighResult } from '../data/filament-types';
import { openEmptyWeightDialog } from '../forms/empty-weight-dialog';
import { PickedSpool, SpoolPicker } from '../picker/spool-picker';
import { EMPTY_SPOOL_WEIGHT, SCALE_WEIGHT, readGrams } from './grams-entry';
import { AfterWeighing } from './weigh-after-save';
import { createAnswers } from './weigh-answers';
import { WeighForm, createWeighForm, emptyValues } from './weigh-form';
import { LivePreview, createLivePreview, previewQuery } from './weigh-preview';
import { createQuestion } from './weigh-question';
import { SpoolFacts, createSpoolFacts, savedTareOf } from './weigh-spool';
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
  imports: [Button, Icon, SaveProblem, SpoolPicker],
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
    const form = this.form();

    return form && form.changed() && !form.noAnswer() ? 'You haven’t saved this weight.' : null;
  });

  private readonly api = inject(ApiClient);

  private readonly injector = inject(Injector);

  private readonly destroyRef = inject(DestroyRef);

  private readonly surfaces = inject(Surfaces);

  private readonly store = inject(FilamentStore);

  private readonly afterWeighing = inject(AfterWeighing);

  private readonly surface = inject(OpenSurface, { optional: true });

  private readonly weightInput = viewChild<ElementRef<HTMLInputElement>>('weightInput');

  private readonly picker = viewChild(SpoolPicker);

  protected readonly form = signal<WeighForm | null>(null);

  private readonly live = signal<LivePreview | null>(null);

  private readonly spoolFacts = signal<SpoolFacts | null>(null);

  /** The weight field was left, or saving was tried: mistakes show from then on. */
  protected readonly isChecked = signal(false);

  /** The spools that were weighed since the drawer opened, for "Save and weigh next". */
  private readonly weighed: string[] = [];

  private isNextWanted = false;

  /** From a stored weighing until the next spool is there, or the drawer is gone. */
  protected readonly isStored = signal(false);

  /** The spool, the fields and the answers wait: what was sent may not change under it. */
  protected readonly locked = computed(() => {
    const form = this.form();

    return this.isStored() || (!!form && (form.saving() || form.noAnswer()));
  });

  protected readonly values = computed(() => this.form()?.values() ?? null);

  protected readonly info = computed(() => this.spoolFacts()?.data() ?? null);

  protected readonly savedTare = computed(() => savedTareOf(this.info()?.spool));

  /** Only what is on screen is sent: with a saved empty weight there is no field for one. */
  private readonly entered = computed(() => {
    const values = this.values();
    const asksEmptyWeight = this.info() !== null && this.savedTare() === null;

    return values && { ...values, tare: asksEmptyWeight ? values.tare : '' };
  });

  protected readonly offers = computed(() => {
    const isDemo = this.info()?.spool.simulated;

    if (!this.print() || isDemo === undefined) {
      return 'both';
    }

    return isDemo ? 'demo' : 'own';
  });

  protected readonly preview = computed(() => this.live()?.preview() ?? null);

  private readonly question = createQuestion({
    values: this.entered,
    preview: this.preview,
    printId: () => this.print()?.attemptId ?? null,
    words: () => this.buttonWords(),
    slot: () => this.info()?.page.slot?.channel ?? null,
  });

  protected readonly answers = createAnswers(this.question, this.form);

  protected readonly view = this.question.view;

  protected readonly entry = computed(() => {
    const values = this.values();

    return readGrams(values?.weight ?? '', SCALE_WEIGHT);
  });

  protected readonly tareProblem = computed(
    () => readGrams(this.values()?.tare ?? '', EMPTY_SPOOL_WEIGHT).problem,
  );

  protected readonly weightProblem = computed(() => {
    const isShown = this.isChecked() || (this.form()?.attempts() ?? 0) > 0;

    return isShown ? this.entry().problem : null;
  });

  protected readonly buttons = computed<PanelButton[]>(() => {
    const buttons = this.view().buttons;

    if (!this.form()?.noAnswer()) {
      return buttons;
    }

    const save = buttons.filter((button) => button.action === 'save').slice(0, 1);

    return [...save, { action: 'cancel', label: 'Close' }];
  });

  /** A surface that asks whether to discard puts its own buttons in place of these. */
  protected readonly isAsking = computed(() => this.surface?.asking() ?? false);

  protected readonly problemNote = computed(() => {
    const form = this.form();

    return {
      problem: computed(() => {
        const problem = form?.problem() ?? null;

        return problem?.code === 'question_changed' ? null : problem;
      }),
      noAnswer: computed(() => form?.noAnswer() ?? false),
    };
  });

  constructor() {
    effect(() => {
      const preview = this.preview();

      if (preview && !this.locked()) {
        untracked(() => this.answers.follow(preview));
      }
    });

    effect(() => {
      const problem = this.form()?.problem();

      untracked(() => {
        if (problem?.code === 'question_changed') {
          const preview = problem.context['preview'] as WeighPreview;

          this.live()?.replace(preview);
          this.answers.follow(preview);
        } else if (problem?.code === 'print_not_measured') {
          this.question.forget();
          this.form()!.fields.useForPrint().value.set(null);
          this.live()?.refresh();
        }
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
      spoolName: () => this.info()?.spool.label ?? 'this spool',
      reopen: () => this.reopen(),
      saved: (result) => this.stored(result),
      savedAfterClosing: (result) => {
        this.store.reload();
        this.afterWeighing.tell(result, form.values().weight);
      },
    });

    this.form.set(form);

    this.spoolFacts.set(createSpoolFacts(() => form.values().spoolId));

    const query = computed(() => previewQuery(this.entered()));
    const weight = computed(() => form.values().weight);

    this.live.set(createLivePreview(query, weight));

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

    if (this.locked() && !worksWhileLocked) {
      return;
    }

    switch (button.action) {
      case 'save':
      case 'next':
        void this.submit(button.action === 'next');
        break;
      case 'save_right':
        this.form()!.fields.isHeavierRight().value.set(true);
        void this.submit();
        break;
      case 'weigh_again':
        this.form()!.fields.weight().value.set('');
        this.isChecked.set(false);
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

  protected async submit(isNextWanted = false): Promise<void> {
    const form = this.form()!;

    // Stored already: the same weighing would be saved again, with a new key.
    if (this.isStored()) {
      return;
    }

    if (!form.saving()) {
      this.isNextWanted = isNextWanted;
    }

    if (form.saving() || form.noAnswer()) {
      await form.save();
      return;
    }

    this.isChecked.set(true);

    if (!form.values().spoolId) {
      this.picker()?.open();
      return;
    }

    if (this.view().fieldProblem) {
      this.focusWeight();
      return;
    }

    if (this.question.shown().running && this.question.when() === null) {
      return;
    }

    form.fields.tare().value.set(this.entered()!.tare);
    form.fields.seen().value.set(this.question.seen());

    if ((await form.save()) === 'invalid') {
      this.focusWeight();
    }
  }

  protected type(field: 'weight' | 'tare', event: Event): void {
    if (this.locked()) {
      return;
    }

    const form = this.form()!;

    form.fields[field]().value.set((event.target as HTMLInputElement).value);

    // Another number needs a new answer to "It's right".
    form.fields.isHeavierRight().value.set(false);

    if (field === 'weight') {
      this.isChecked.set(false);
    }
  }

  protected choose(kind: Choices['kind'], value: string): void {
    if (!this.locked()) {
      this.answers.choose(kind, value);
    }
  }

  protected picked(choice: PickedSpool): void {
    if (choice.kind === 'spool') {
      this.changeSpool(choice.spool.id);
    }
  }

  private changeSpool(spoolId: string): void {
    // Also a list that was opened before the save.
    if (this.locked()) {
      return;
    }

    const fields = this.form()!.fields;

    fields.spoolId().value.set(spoolId);
    fields.tare().value.set('');
    this.answers.forget();
  }

  protected async addSpool(name: string): Promise<void> {
    if (this.locked()) {
      return;
    }

    const added = await openAddSpoolDrawer(this.surfaces, { name }).closed;

    if (added) {
      this.changeSpool(added.spoolId);
    }
  }

  protected async changeEmptyWeight(origin?: HTMLElement): Promise<void> {
    const spoolId = this.values()?.spoolId;

    if (!spoolId || this.locked()) {
      return;
    }

    const changed = await openEmptyWeightDialog(this.surfaces, { spoolId, origin }).closed;

    if (changed) {
      // The one from the dialog counts, not what was typed here before.
      this.form()!.fields.tare().value.set('');
      this.spoolFacts()?.reload();
      this.live()?.refresh();
      this.store.reload();
    }
  }

  private stored(result: WeighResult): void {
    const typed = this.form()!.values().weight;

    this.isStored.set(true);
    this.weighed.push(result.spool.id);
    this.store.reload();
    this.saved.emit(result);

    // In the form of a print the form itself shows the result.
    if (this.print()) {
      this.finished.emit();
    } else if (this.isNextWanted) {
      this.goOnToNext(result, typed);
    } else {
      this.afterWeighing.tell(result, typed);
      this.finished.emit();
    }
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

    this.form()!.load({ values: emptyValues(spool.id, null), version: null });
    this.question.forget();
    this.isStored.set(false);
    this.isChecked.set(false);
    this.focusWeight();
  }

  private focusWeight(): void {
    afterNextRender(() => this.weightInput()?.nativeElement.focus(), { injector: this.injector });
  }
}
