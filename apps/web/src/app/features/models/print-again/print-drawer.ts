/**
 * Print again and Plan a print (D2). Shows the server's answer to what is chosen and asks again
 * 400 ms after the last change. The drawer works out no grams, state or "enough" itself, and
 * nothing in it starts a print.
 */
import { DOCUMENT } from '@angular/common';
import {
  Component,
  DestroyRef,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  effect,
  inject,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { Observable, Subscription, firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { RequestKey } from '../../../core/api/idempotency';
import { ApiProblem } from '../../../core/api/problem';
import { PendingSaves } from '../../../core/saves/pending-saves';
import { SaveEnd } from '../../../core/saves/tracked-save';
import { Connection } from '../../../core/shell/connection';
import { gramsMistake, tidyTime, timeMistake } from '../../../shared/estimate/estimate-values';
import { durationText } from '../../../shared/ui/forms/values/duration-text';
import { gramsText } from '../../../shared/ui/forms/values/grams-text';
import { Button } from '../../../shared/ui/button/button';
import { Note } from '../../../shared/ui/feedback';
import {
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitFieldDirective,
  SubmitSummary,
  type SubmitIssue,
} from '../../../shared/ui/forms';
import { QueueActions } from '../../planner/add-models/queue-actions';
import { formatWhen } from '../../../shared/ui/numbers';
import { PrintResultForms } from '../../../shared/prints/result-form/print-result-forms';
import { stateWords, verdictLines } from '../../../shared/figures/figure-words';
import {
  ExtraChoice,
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  Surfaces,
  injectSurface,
  openPickList,
} from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { openAddSpoolDrawer } from '../../filament/add/add-spool-drawer';
import { openWeighDrawer } from '../../filament/weigh/weigh-drawer';
import { modelLinks } from '../data/model-links';
import { PrintFilesBlock } from './file-block';
import type { PrintAgainData } from './open-print-again';
import {
  Choices,
  MOST_COPIES,
  channelsOf,
  closingSentence,
  hasMistake,
  hasTypedFigures,
  lineKey,
  ofOtherPlates,
  plateKey,
  startChoices,
  withFilament,
  wishOf,
} from './print-choices';
import {
  FigureDecision,
  PrintMemory,
  PrintRequest,
  Shown,
  TypedAgainst,
  UnsettledSave,
  figureDecisionText,
} from './print-memory';
import type {
  CheckedLine,
  FilamentQuestion,
  Need,
  PrintAgain,
  PrintPlate,
  PrintWish,
  SmallestChange,
} from './print-types';
import {
  FIGURES_FROM,
  LIMIT_WORDS,
  changeWords,
  duration,
  fitTitle,
  incompleteWords,
  fits,
  grams,
  needWords,
  optionWords,
  plateTitle,
  sinceWords,
  spoolName,
  spoolText,
  timeRows,
  verdictWords,
} from './print-words';

const DEBOUNCE_MS = 400;

const REFRESH_MS = 60_000;

const MOST_LINES = 16;

/** States of figures that a plan can go by; with any other they don't count. */
const COUNTING: readonly (string | null)[] = ['current', 'incomplete'];

/** What the server answers when the figures are saved; also what a look-up finds stored. */
interface SavedFigures {
  event_ids: string[];

  plate_ids: string[];
}

/** One line of a plate as the drawer draws it. */
interface LineRow {
  key: string;

  channel: number;

  title: string;

  checked: CheckedLine | null;

  gramsText: string;

  /** What the server has for it, as text; "Unknown" when it has nothing. */
  shownGrams: string;

  source: string;

  notUsed: boolean;

  mistake: string;

  isAdded: boolean;
}

@Component({
  selector: 'app-print-drawer',
  imports: [
    Button,
    Note,
    PrintFilesBlock,
    QueueActions,
    RouterLink,
    SubmitFeedbackDirective,
    SubmitFieldDirective,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
  ],
  templateUrl: './print-drawer.html',
})
export class PrintDrawer {
  protected readonly surface = injectSurface<PrintAgainData>();

  protected readonly modelId = this.surface.data.modelId;

  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly results = inject(PrintResultForms);

  private readonly memory = inject(PrintMemory);

  private readonly pending = inject(PendingSaves);

  private readonly document = inject(DOCUMENT);

  private readonly injector = inject(Injector);

  /** What there is to say about a save, beside the buttons. */
  private readonly saveNote = viewChild<ElementRef<HTMLElement>>('saveNote');

  protected readonly connection = inject(Connection);

  /** A save from before the drawer was closed, of which the outcome isn't known. */
  private readonly earlier = this.memory.unsettledOf(this.modelId);

  private readonly kept = this.earlier?.shown ?? this.memory.take(this.modelId);

  private started: Choices = this.kept?.started ?? startChoices(this.surface.data.query);

  protected readonly choices = signal<Choices>(
    this.kept?.choices ?? startChoices(this.surface.data.query),
  );

  protected readonly answer = signal<PrintAgain | null>(this.earlier?.shown.answer ?? null);

  /** What the answer was asked for, to know whether it is the newest one. */
  private readonly answeredFor = signal('');

  protected readonly problem = signal<string | null>(null);

  /** Something changed elsewhere (M42.20): nothing is added until the owner has looked again. */
  protected readonly isStale = signal(false);

  protected readonly isSaving = signal(false);

  /** The plate's figures are other ones than when the owner started typing. */
  protected readonly figuresChanged = signal(false);

  private typedAgainst: TypedAgainst | null = this.kept?.typedAgainst ?? null;

  /**
   * A save got no answer. The same request stays, with its key, until its result is known: a new
   * question or changed request could repeat a change before its outcome is known.
   */
  protected readonly unanswered = signal<UnsettledSave | null>(null);

  protected readonly queued = signal(false);

  protected readonly added = signal<{ answer: PrintAgain; plates: number } | null>(null);

  protected readonly addProblem = signal<string | null>(this.kept?.problem ?? null);

  protected readonly showsAllTimes = signal(false);

  /** Plates whose form is open. It stays open, also once the server has all its figures. */
  private readonly openForms = signal<ReadonlySet<string>>(new Set());

  private readonly wish = computed<PrintWish>(() => wishOf(this.choices(), this.answer()));

  private readonly wishText = computed(() => JSON.stringify(this.wish()));

  protected readonly isWaiting = computed(() => this.answeredFor() !== this.wishText());

  private addressSpool = this.kept ? null : (this.surface.data.query['spool'] ?? null);

  private readonly addKey = new RequestKey();

  private readonly figuresKey = new RequestKey();

  private request: Subscription | null = null;

  private timer: ReturnType<typeof setTimeout> | undefined;

  protected readonly title = computed(() => {
    const answer = this.answer();

    if (!answer) {
      return 'Print again';
    }

    return fitTitle(answer) ?? (answer.button === 'plan_a_print' ? 'Plan a print' : 'Print again');
  });

  protected readonly unsaved = computed(() => {
    // While a save has no answer, closing asks nothing: the look-up goes on (D0).
    if (this.added() || this.unanswered()) {
      return null;
    }

    const answer = this.answer();
    const choices = this.choices();
    const chosenSpool = Object.values(choices.spools).at(-1);
    const spool = answer?.spool_choices
      .flatMap((line) => line.options)
      .find((option) => option.spool.spool_id === chosenSpool);

    const approved = answer?.questions.find((question) => question.is_approved);
    const swap =
      approved?.kind === 'colour' && approved.to_colour && approved.from_colour
        ? `${approved.to_colour.toLowerCase()} instead of ${approved.from_colour.toLowerCase()}`
        : null;

    return closingSentence(choices, this.started, {
      swap,
      revision: answer?.revision.label ?? '',
      spool: spool?.spool.label ?? null,
    });
  });

  protected readonly extraChoice = computed<ExtraChoice | null>(() => {
    const choices = this.choices();

    return hasTypedFigures(choices) && !hasMistake(choices) && !this.unanswered()
      ? { label: 'Save figures', run: () => this.saveFigures() }
      : null;
  });

  protected readonly canAdd = computed(
    () =>
      !!this.answer()?.can_add &&
      !this.isWaiting() &&
      !this.isStale() &&
      // Adding stores what was typed too.
      !this.figuresChanged() &&
      !hasMistake(this.choices()) &&
      !this.connection.isOffline(),
  );

  protected readonly missingTime = computed(() => {
    const answer = this.answer();
    const need = answer?.still_needed.find((one) => one.code === 'print_time');

    if (!answer || !need) {
      return null;
    }

    return answer.plates.find(
      (plate) => plate.is_ticked && plate.plate_id === (need.plate_id ?? null),
    );
  });

  protected readonly addReason = computed(() => {
    const held = this.unanswered();

    if (held) {
      return held.action === 'add' ? null : 'Check whether the figures were saved.';
    }

    const answer = this.answer();

    if (!answer || this.canAdd()) {
      return null;
    }

    if (this.connection.isOffline()) {
      return 'Needs a connection';
    }

    if (this.figuresChanged()) {
      return 'The saved estimate changed. Review it beside your figures.';
    }

    if (hasMistake(this.choices())) {
      return 'Correct the marked grams or print time.';
    }

    if (this.isStale()) {
      return 'Work it out again to continue.';
    }

    if (this.isWaiting()) {
      return this.problem() ? 'Try again to check the plan.' : 'Checking your choices…';
    }

    const need =
      answer.still_needed.find((one) => one.code === 'print_time') ?? answer.still_needed[0];

    return need ? needWords(need, answer.plates) : 'Check the choices above to continue.';
  });

  protected readonly quickWish = computed(() => {
    const answer = this.answer();
    const plates = answer?.plates.filter((plate) => plate.is_ticked) ?? [];
    if (!answer || !plates.length) {
      return null;
    }
    const subset = plates.length > 1 && plates.length !== answer.plates.length;
    const ids = plates.map((plate) => plate.plate_id).filter((id) => id !== null);
    // A row that has not been saved yet cannot identify a subset. Never expand it to all plates.
    if (subset && ids.length !== plates.length) return null;
    return {
      model_id: this.modelId,
      revision_id: answer.revision.revision_id,
      plate_id: plates.length === 1 ? plates[0].plate_id : null,
      ...(subset ? { plate_ids: ids } : {}),
      sets: this.choices().copies,
    };
  });

  protected readonly feedback = new SubmitFeedback({
    revision: this.wishText,
    validate: () => this.blockers(),
    submit: () => this.add(),
  });

  private blockers(): SubmitIssue[] {
    const answer = this.answer();
    if (this.queued()) {
      return [{ message: 'These copies are in the queue. Change them in What to print.' }];
    }
    if (!answer || this.unanswered()?.action === 'add' || this.added()) {
      return [];
    }

    if (this.unanswered()) {
      return [{ message: 'Check whether the figures were saved.' }];
    }
    const issues: SubmitIssue[] = [];
    for (const plate of answer.plates.filter((one) => one.is_ticked)) {
      for (const row of this.rowsOf(plate)) {
        if (row.mistake) {
          issues.push({ field: row.key, message: row.mistake });
        }
      }
      const time = this.timeOf(plate);
      if (time.mistake) {
        issues.push({ field: this.timeFieldId(plate), message: time.mistake });
      }
    }
    if (issues.length || this.canAdd()) {
      return issues;
    }
    if (
      !this.isWaiting() &&
      !this.isStale() &&
      !this.figuresChanged() &&
      !this.connection.isOffline()
    ) {
      for (const need of answer.still_needed) {
        const plate = answer.plates.find((one) => one.plate_id === need.plate_id);
        const time = need.code === 'print_time' && plate && !this.needsSlice(plate);
        issues.push({
          message: needWords(need, answer.plates),
          field: time && plate ? this.timeFieldId(plate) : null,
        });
      }
    }
    return issues.length
      ? issues
      : [{ message: this.addReason() ?? 'Review the selected plates.' }];
  }

  protected readonly canSave = computed(
    () =>
      !this.isWaiting() &&
      !this.isStale() &&
      !this.figuresChanged() &&
      !this.unanswered() &&
      !hasMistake(this.choices()) &&
      !this.connection.isOffline() &&
      !!this.answer(),
  );

  protected readonly hasTyped = computed(() => hasTypedFigures(this.choices()));

  protected readonly times = computed(() => {
    const answer = this.added()?.answer ?? this.answer();
    const ticked = answer?.plates.filter((plate) => plate.is_ticked) ?? [];

    return answer?.times ? timeRows(answer.times, ticked, Date.now()) : [];
  });

  protected readonly limitText = computed(() => {
    const limited = (this.added()?.answer ?? this.answer())?.times?.limited;

    return limited ? LIMIT_WORDS[limited] : null;
  });

  protected readonly since = computed(() => {
    const since = this.answer()?.since;

    if (!since) {
      return null;
    }

    return {
      title: since.is_print_that_fit ? 'Since the print that fit' : 'Since your last good print',
      facts: since.facts.map(sinceWords),
    };
  });

  /** "Nobody checked if this one fits": from two copies on, or when it was printed before. */
  protected readonly isUnchecked = computed(() => {
    const answer = this.answer();

    if (!answer) {
      return false;
    }

    return !answer.since?.is_print_that_fit && (answer.copies >= 2 || !!answer.last_print);
  });

  protected readonly words = {
    changeWords,
    duration,
    incompleteWords,
    grams,
    needWords,
    plateTitle,
    spoolText,
    spoolName,
    stateWords,
    verdictLines,
    verdictWords,
    from: FIGURES_FROM,
  };

  protected readonly mostCopies = MOST_COPIES;

  constructor() {
    if (this.earlier) {
      this.showUnsettled(this.earlier);
    }

    this.askAfterChanges();
    this.takeOverAfterReload();
    effect(() => {
      if (this.memory.restored()) {
        const plates = this.answer()?.plates ?? [];

        untracked(() => {
          for (const { plate_id } of plates) {
            if (plate_id) {
              this.memory.resumePlateDecision(this.modelId, plate_id, () => this.ask());
            }
          }
        });
      }
    });
    this.showSaveNote();
    this.keepFormsOpen();
    this.refreshWhileVisible();

    inject(DestroyRef).onDestroy(() => {
      clearTimeout(this.timer);
      this.request?.unsubscribe();
    });
  }

  // --- Asking -------------------------------------------------------------------------------------

  protected ask(): void {
    if (untracked(this.unanswered)) {
      return;
    }

    const text = untracked(this.wishText);

    clearTimeout(this.timer);
    // A later question drops the earlier one, so an old answer never arrives after it.
    this.request?.unsubscribe();
    this.request = this.post(untracked(this.wish)).subscribe({
      next: (answer) => {
        this.takeAnswer(answer);
        this.answeredFor.set(text);
        this.problem.set(null);
        this.takeAddressSpool(answer);
      },
      error: (problem: ApiProblem) => this.problem.set(problem.detail),
    });
  }

  private takeAnswer(answer: PrintAgain): void {
    this.answer.set(answer);

    const choices = untracked(this.choices);
    const against = this.typedAgainst;

    // Nothing typed, also none set aside: there is nothing to check against older figures.
    if (!hasTypedFigures(choices) && Object.keys(choices.aside).length === 0) {
      this.typedAgainst = null;
      this.figuresChanged.set(false);
    } else if (
      against &&
      against.revision === answer.revision.revision_id &&
      against.basis !== answer.figures_basis
    ) {
      this.figuresChanged.set(true);
    }
  }

  private againstNow(answer: PrintAgain): TypedAgainst {
    return { revision: answer.revision.revision_id, basis: answer.figures_basis };
  }

  /** The owner has seen the new figures: from now on what is typed goes with them. */
  protected acceptFigures(): void {
    this.typedAgainst = this.againstNow(this.answer()!);
    this.figuresChanged.set(false);
    this.isStale.set(false);
    this.addProblem.set(null);
  }

  protected lookAgain(): void {
    this.isStale.set(false);
    this.addProblem.set(null);
    this.ask();
  }

  private post(wish: PrintWish): Observable<PrintAgain> {
    return this.api.post('/api/v1/catalogue/models/{model_id}/print-again', {
      path: { model_id: this.modelId },
      body: wish,
    });
  }

  private askAfterChanges(): void {
    let isFirst = true;

    effect(() => {
      this.wishText();

      untracked(() => {
        clearTimeout(this.timer);

        if (isFirst) {
          isFirst = false;
          this.ask();
        } else {
          this.timer = setTimeout(() => this.ask(), DEBOUNCE_MS);
        }
      });
    });
  }

  /** Free filament and figures can change elsewhere: every minute and when the tab comes back. */
  private refreshWhileVisible(): void {
    const refresh = () => {
      const isBusy = this.isWaiting() || this.added() || this.unanswered();

      if (this.document.visibilityState !== 'visible' || isBusy) {
        return;
      }

      const before = this.answer()?.basis;
      const text = this.wishText();

      this.request?.unsubscribe();
      this.request = this.post(this.wish()).subscribe({
        next: (answer) => {
          if (text !== this.wishText()) {
            return;
          }

          this.isStale.update((isStale) => isStale || (!!before && before !== answer.basis));
          this.takeAnswer(answer);
        },
        error: () => undefined,
      });
    };
    const timer = setInterval(refresh, REFRESH_MS);

    this.document.addEventListener('visibilitychange', refresh);

    inject(DestroyRef).onDestroy(() => {
      clearInterval(timer);
      this.document.removeEventListener('visibilitychange', refresh);
    });
  }

  private keepFormsOpen(): void {
    effect(() => {
      const answer = this.answer();

      if (!answer) {
        return;
      }

      untracked(() => {
        const open = new Set(this.openForms());
        const choices = this.choices();

        for (const plate of answer.plates) {
          const key = plateKey(plate.plate_id);
          const needsGrams = plate.lines.length === 0 || plate.lines.some((line) => !line.grams);
          const isNewColour = answer.questions.some(
            (question) =>
              question.is_approved &&
              question.kind === 'colour' &&
              question.plate_id === plate.plate_id,
          );
          const isTyped = channelsOf(choices, plate).some(
            (channel) => choices.typed[lineKey(plate.plate_id, channel)],
          );

          // Old figures show as they are; the owner opens the form for them.
          if (
            !this.needsSlice(plate) &&
            (isTyped || isNewColour || (needsGrams && !plate.figures))
          ) {
            open.add(key);
          }
        }

        if (open.size !== this.openForms().size) {
          this.openForms.set(open);
        }
      });
    });
  }

  // --- What the plates and lines show -------------------------------------------------------------

  /** After the OK for another material only a new sliced file gives figures (D2, M73.7). */
  protected needsSlice(plate: PrintPlate): boolean {
    const isOtherMaterial = this.answer()!.questions.some(
      (question) =>
        question.is_approved &&
        question.kind === 'material' &&
        question.plate_id === plate.plate_id,
    );

    return isOtherMaterial && (!plate.figures || !COUNTING.includes(plate.state));
  }

  protected isFormOpen(plate: PrintPlate): boolean {
    return !this.needsSlice(plate) && this.openForms().has(plateKey(plate.plate_id));
  }

  protected openForm(plate: PrintPlate): void {
    this.openForms.update((open) => new Set(open).add(plateKey(plate.plate_id)));
  }

  protected timeFieldId(plate: PrintPlate): string {
    return `print-time-${plateKey(plate.plate_id)}`;
  }

  protected revealTime(plate: PrintPlate): () => void {
    return () => this.openForm(plate);
  }

  protected openTime(plate: PrintPlate): void {
    this.openForm(plate);
    afterNextRender(() => this.document.getElementById(this.timeFieldId(plate))?.focus(), {
      injector: this.injector,
    });
  }

  protected rowsOf(plate: PrintPlate): LineRow[] {
    const choices = this.choices();
    const answer = this.answer()!;
    const channels = channelsOf(choices, plate);
    const added = choices.added[plateKey(plate.plate_id)] ?? [];

    return channels.map((channel) => {
      const key = lineKey(plate.plate_id, channel);
      const line = plate.lines.find((one) => one.channel === channel);
      const typed = choices.typed[key];
      const checked = answer.lines.find(
        (one) => one.plate_id === plate.plate_id && one.channel === channel,
      );
      const colour = [line?.colour_name, line?.material].filter(Boolean).join(' ');
      const value = typed ? typed.grams : gramsText(line?.grams ?? null);

      return {
        key,
        channel,
        title: colour || (channels.length > 1 ? `Filament ${channel}` : 'Filament'),
        checked: checked ?? null,
        gramsText: value,
        shownGrams: grams(line?.grams),
        source: line?.grams_from ? FIGURES_FROM[line.grams_from] : '',
        notUsed: typed?.notUsed ?? false,
        mistake: typed
          ? gramsMistake({
              colour: { channel },
              grams: typed.grams,
              isUsed: !typed.notUsed,
              isAdded: false,
            })
          : '',
        isAdded: added.includes(channel),
      };
    });
  }

  protected timeOf(plate: PrintPlate): { hours: string; minutes: string; mistake: string } {
    const typed = this.choices().times[plateKey(plate.plate_id)];
    const shown = typed ?? durationText(plate.duration_s);

    return {
      ...shown,
      mistake: typed ? timeMistake({ key: '', lines: [], ...typed }) : '',
    };
  }

  protected canAddColour(plate: PrintPlate): boolean {
    return plate.figures === null && this.rowsOf(plate).length < MOST_LINES;
  }

  /** A spool question stands in the place of the line until it is answered. */
  protected questionOf(row: LineRow, plate: PrintPlate) {
    return this.answer()!.questions.find(
      (one) => one.plate_id === plate.plate_id && one.channel === row.channel,
    );
  }

  protected usedSpool(line: CheckedLine) {
    const spool = line.spools.at(-1);

    return spool?.used_by ? spool : null;
  }

  protected needsWeighing(line: CheckedLine): boolean {
    return (
      line.verdict === 'never_weighed' ||
      line.verdict === 'in_use' ||
      line.doubts.includes('rough_weight')
    );
  }

  // --- What the owner does ------------------------------------------------------------------------

  private change(changes: Partial<Choices>): void {
    this.addProblem.set(null);
    this.choices.update((choices) => ({ ...choices, ...changes }));

    const answer = this.answer();

    if (!this.typedAgainst && answer && hasTypedFigures(this.choices())) {
      this.typedAgainst = this.againstNow(answer);
    }
  }

  /** A change of the spool or the OK of one line: typed figures stay with their filament. */
  private changeFilament(key: string, changes: Partial<Choices>): void {
    const before = this.choices();

    this.change(withFilament(before, { ...before, ...changes }, key.split(':')[0]));
  }

  protected setCopies(value: number): void {
    const copies = Math.min(MOST_COPIES, Math.max(1, Math.trunc(value) || this.choices().copies));

    this.change({ copies });
    this.writeAddress();
  }

  protected setGrams(row: LineRow, event: Event): void {
    const value = (event.target as HTMLInputElement).value;

    this.change({
      typed: { ...this.choices().typed, [row.key]: { grams: value, notUsed: false } },
    });
  }

  protected setNotUsed(row: LineRow, notUsed: boolean): void {
    this.change({
      typed: { ...this.choices().typed, [row.key]: { grams: row.gramsText, notUsed } },
    });
  }

  protected setTime(plate: PrintPlate, field: 'hours' | 'minutes', event: Event): void {
    const { hours, minutes } = this.timeOf(plate);
    const next = { hours, minutes, [field]: (event.target as HTMLInputElement).value };

    this.change({ times: { ...this.choices().times, [plateKey(plate.plate_id)]: next } });
  }

  protected leaveTime(plate: PrintPlate): void {
    const key = plateKey(plate.plate_id);
    const typed = this.choices().times[key];

    if (typed) {
      const tidy = tidyTime({ key: '', lines: [], ...typed });

      this.change({
        times: { ...this.choices().times, [key]: { hours: tidy.hours, minutes: tidy.minutes } },
      });
    }
  }

  protected addColour(plate: PrintPlate): void {
    const key = plateKey(plate.plate_id);
    const channel = Math.max(...this.rowsOf(plate).map((row) => row.channel)) + 1;
    const added = this.choices().added;

    this.change({ added: { ...added, [key]: [...(added[key] ?? []), channel] } });
  }

  protected removeColour(plate: PrintPlate, row: LineRow): void {
    const key = plateKey(plate.plate_id);
    const { typed, spools, approved, added } = this.choices();

    this.change({
      added: { ...added, [key]: (added[key] ?? []).filter((one) => one !== row.channel) },
      typed: without(typed, row.key),
      spools: without(spools, row.key),
      approved: without(approved, row.key),
    });
  }

  protected toggleChoice(plate: PrintPlate): void {
    const answer = this.answer()!;
    const ticked = answer.plates.filter((one) => one.is_ticked).map((one) => one.plate_id!);
    const next = plate.is_ticked
      ? ticked.filter((id) => id !== plate.plate_id)
      : [...ticked, plate.plate_id!];

    // At least one plate stays on.
    if (next.length > 0) {
      this.change({ plateIds: next.length === answer.plates.length ? null : next });
    }
  }

  /** `question`: what is said yes to; null puts the plate's own filament back ("Keep black"). */
  protected approve(row: LineRow, question: FilamentQuestion | null): void {
    const approved = { ...this.choices().approved };
    const spools = { ...this.choices().spools };

    if (question) {
      approved[row.key] = `${question.to_material}/${question.to_colour}`;
    } else {
      // The spool the app proposes comes back.
      delete approved[row.key];
      delete spools[row.key];
    }

    this.changeFilament(row.key, { approved, spools });
    this.writeAddress();
  }

  /** Another spool hasn't had the owner's OK yet. */
  private pickSpool(key: string, spoolId: string): void {
    this.changeFilament(key, {
      spools: { ...this.choices().spools, [key]: spoolId },
      approved: without(this.choices().approved, key),
    });
    this.writeAddress();
  }

  protected chooseSpool(plate: PrintPlate, row: LineRow, origin: EventTarget | null): void {
    const options =
      this.answer()!.spool_choices.find(
        (one) => one.plate_id === plate.plate_id && one.channel === row.channel,
      )?.options ?? [];
    const list = openPickList<string>(this.surfaces, {
      title: 'Choose a spool',
      origin: origin as HTMLElement,
      state: signal({
        status: 'ready' as const,
        options: options.map((option) => ({
          value: option.spool.spool_id,
          ...optionWords(option),
        })),
      }),
      chosen: row.checked?.spools.at(-1)?.spool.spool_id,
    });

    void list.closed.then((result) => {
      if (result && 'picked' in result) {
        this.pickSpool(row.key, result.picked);
      }
    });
  }

  protected chooseRevision(origin: EventTarget | null): void {
    const answer = this.answer()!;
    const list = openPickList<string>(this.surfaces, {
      title: 'Which revision',
      origin: origin as HTMLElement,
      state: signal({
        status: 'ready' as const,
        options: answer.revisions.map((one) => ({
          value: one.revision_id,
          text: `Revision ${one.label}`,
          detail: one.is_in_use ? 'In use' : '',
        })),
      }),
      chosen: answer.revision.revision_id,
    });

    void list.closed.then((result) => {
      if (result && 'picked' in result && result.picked !== answer.revision.revision_id) {
        // Another revision has other plates and figures: what belonged to them goes.
        this.openForms.set(new Set());
        this.typedAgainst = null;
        this.figuresChanged.set(false);
        this.change({
          ...startChoices({}),
          copies: this.choices().copies,
          revisionId: result.picked,
        });
        this.writeAddress();
      }
    });
  }

  protected chooseFile(origin: HTMLElement): void {
    const choices = this.answer()!.files.choices;
    const list = openPickList<string>(this.surfaces, {
      title: 'Choose the file to print',
      origin,
      state: signal({
        status: 'ready' as const,
        options: choices.map((one) => ({
          value: one.model_file_id,
          text: one.name,
          detail: stateWords(one.state).word,
        })),
      }),
      chosen: choices.find((one) => one.is_chosen)?.model_file_id,
    });

    void list.closed.then((result) => {
      if (result && 'picked' in result) {
        this.change({ fileId: result.picked });
      }
    });
  }

  protected takeChange(change: SmallestChange, origin: EventTarget | null): void {
    switch (change.kind) {
      case 'fewer_copies':
        this.setCopies(change.copies!);
        break;
      case 'fewer_plates':
        this.change({ plateIds: [...change.plate_ids!] });
        break;
      case 'weigh_spool':
        this.weigh(change.spool!.spool_id);
        break;
      case 'another_spool': {
        // The server offers it only when one line doesn't fit, also when nobody can tell.
        const short = this.answer()!.lines.find((line) => !fits(line));

        if (short && change.spool) {
          this.pickSpool(lineKey(short.plate_id, short.channel), change.spool.spool_id);
        } else {
          (origin as HTMLElement).focus();
        }

        break;
      }
    }
  }

  protected weigh(spoolId: string): void {
    this.stepAway(() => openWeighDrawer(this.surfaces, { spoolId }).closed);
  }

  protected addSpool(): void {
    this.stepAway(() => openAddSpoolDrawer(this.surfaces, { name: '' }).closed);
  }

  protected confirmPrint(printId: string): void {
    this.stepAway(() => this.results.open({ use: 'confirm', printId }, this.document.body));
  }

  /** Another form takes this drawer's place; it comes back with everything typed. */
  private stepAway(open: () => Promise<unknown>): void {
    const router = this.router;
    const link = modelLinks.printAgain(this.modelId);
    const queryParams = this.addressQuery();

    this.memory.keep(this.modelId, {
      choices: this.choices(),
      started: this.started,
      typedAgainst: this.typedAgainst,
    });
    void this.surface.closed.then(async () => {
      await open();
      await router.navigate([link], { queryParams });
    });
    this.surface.close();
  }

  protected useFigures(need: Need): void {
    const plate = this.answer()!.plates.find((one) => one.plate_id === need.plate_id);
    const id = plate?.figures?.summary.estimate_id;

    if (plate?.plate_id && id) {
      void this.saveDecision(plate.plate_id, { action: 'use', estimateId: id });
    }
  }

  protected confirmFigures(plate: PrintPlate): void {
    const figures = plate.figures;

    if (plate.plate_id && figures) {
      void this.saveDecision(plate.plate_id, {
        action: 'confirm',
        estimateId: figures.summary.estimate_id,
        body: { outcome_key: figures.outcome_key, also: [] },
      });
    }
  }

  protected isPlateSaving(plateId?: string | null): boolean {
    return !!plateId && this.memory.isPlateSaving(plateId);
  }

  private async saveDecision(plateId: string, request: FigureDecision): Promise<void> {
    const answer = this.answer();

    this.memory.resumePlateDecision(this.modelId, plateId, () => undefined);

    if (!answer || this.isSaving() || this.unanswered() || this.isPlateSaving(plateId)) {
      return;
    }

    const held = this.start(this.figuresKey.keyFor(request), request, answer, plateId);

    this.addProblem.set(null);
    this.isSaving.set(true);
    this.surface.setSaving(true);

    const end = await held.save.send();

    this.isSaving.set(false);
    this.surface.setSaving(false);

    if (!end && held.save.isWaiting()) {
      this.showUnsettled(held);
    }
  }

  private decisionEnded(
    action: FigureDecision['action'],
    end: SaveEnd<unknown>,
    shown: Shown,
  ): boolean {
    const { savedText, notSaved } = figureDecisionText(action);

    if (!this.surface.isOpen()) {
      return this.memory.reportClosedDrawer(this.modelId, action, end, shown);
    }

    this.unanswered.set(null);
    this.figuresKey.reset();

    if (end.kind === 'refused' || end.kind === 'closed') {
      const text = `${notSaved} ${end.problem.detail}`;

      this.addProblem.set(text);
      this.ask();

      return false;
    }

    // The owner's own change of the figures is no reason to warn.
    this.typedAgainst = null;
    this.memory.noteStored();
    this.toasts.success(savedText);

    this.ask();

    return true;
  }

  /** True when the figures are saved, so that the closing question may let the drawer go. */
  protected async saveFigures(): Promise<boolean> {
    const answer = this.answer();

    if (!answer || !this.canSave()) {
      return false;
    }

    const body = { wish: this.wish(), figures_basis: answer.figures_basis };
    const held = this.start(this.figuresKey.keyFor(body), { action: 'figures', body }, answer);

    this.isSaving.set(true);

    const end = await held.save.send();

    this.isSaving.set(false);

    if (!end) {
      this.showUnsettled(held);

      return false;
    }

    return held.outcome;
  }

  private figuresEnded(end: SaveEnd<unknown>, answer: PrintAgain): boolean {
    const isOpen = this.surface.isOpen();

    this.unanswered.set(null);
    this.addProblem.set(null);

    if (end.kind === 'refused' || end.kind === 'closed') {
      const { problem } = end;

      if (end.kind === 'closed' || problem.isAboutKey) {
        this.figuresKey.reset();
      }

      if (!isOpen) {
        this.toasts.error(`The figures aren’t saved. ${problem.detail}`);
      } else {
        if (problem.code === 'changed_meanwhile') {
          this.figuresChanged.set(true);
        } else {
          this.addProblem.set(problem.detail);
        }

        this.ask();
      }

      return false;
    }

    this.figuresKey.reset();
    this.memory.noteStored();

    // A look-up can know that it is saved without the answer: then there is no Undo.
    const saved = end.kind === 'done' ? (end.saved as SavedFigures | null) : null;
    const plateIds =
      saved?.plate_ids ??
      answer.plates.filter((plate) => plate.is_ticked).map((plate) => plate.plate_id ?? '');

    this.sayFiguresSaved(answer, saved?.event_ids ?? []);

    if (!isOpen) {
      return true;
    }

    const { typed, times, added } = this.choices();
    const left = {
      typed: ofOtherPlates(typed, plateIds),
      times: ofOtherPlates(times, plateIds),
      added: ofOtherPlates(added, plateIds),
      aside: {},
    };
    const isAllSaved = !hasTypedFigures({ ...this.choices(), ...left });

    this.typedAgainst = null;

    if (isAllSaved) {
      this.openForms.set(new Set());
      this.change({ typed: {}, times: {}, added: {}, aside: {} });
    } else {
      this.change(left);
      this.addProblem.set(
        'The figures you typed for a plate that isn’t ticked aren’t saved. Tick it to save them.',
      );
    }

    this.ask();

    return isAllSaved;
  }

  // --- A save of which the outcome isn't known ----------------------------------------------------

  private start(
    key: string,
    request: PrintRequest,
    answer: PrintAgain,
    plateId?: string,
  ): UnsettledSave {
    const shown = {
      answer,
      choices: this.choices(),
      started: this.started,
      typedAgainst: this.typedAgainst,
    };

    return this.memory.start(
      this.modelId,
      key,
      { request, shown, plateId },
      this.tellerOf(request.action, shown),
    );
  }

  private tellerOf(action: UnsettledSave['action'], shown: Shown): UnsettledSave['tell'] {
    switch (action) {
      case 'add':
        return (end) => this.addEnded(end, shown.answer);
      case 'figures':
        return (end) => this.figuresEnded(end, shown.answer);
      default:
        return (end) => this.decisionEnded(action, end, shown);
    }
  }

  /**
   * Opened before the session was known, such as offline: the save from before the reload is only
   * back by now.
   */
  private takeOverAfterReload(): void {
    effect(() => {
      if (!this.memory.restored()) {
        return;
      }

      untracked(() => {
        const earlier = this.unanswered() ? null : this.memory.unsettledOf(this.modelId);

        if (earlier) {
          this.answer.set(earlier.shown.answer);
          this.choices.set(earlier.shown.choices);
          this.started = earlier.shown.started;
          this.typedAgainst = earlier.shown.typedAgainst;
          this.showUnsettled(earlier);
        }
      });
    });
  }

  /** On a phone the buttons are at the end of the page, so a new drawer has to scroll to them. */
  private showSaveNote(): void {
    effect(() => {
      // While the question about closing shows, it stands in the place of the note.
      if (this.unanswered() && !this.surface.asking()) {
        afterNextRender(
          () => this.saveNote()?.nativeElement.scrollIntoView?.({ block: 'nearest' }),
          { injector: this.injector },
        );
      }
    });
  }

  /** Nothing is asked or sent anew; this drawer now says how it ends. */
  private showUnsettled(held: UnsettledSave): void {
    clearTimeout(this.timer);
    this.request?.unsubscribe();
    held.tell = this.tellerOf(held.action, held.shown);
    this.unanswered.set(held);
    this.answeredFor.set(untracked(this.wishText));

    // "Add to plan" is pressed again by the owner; the figures are only looked up.
    this.addProblem.set(
      held.action === 'add'
        ? 'No answer. It may have worked. Press “Add to plan” again, nothing is added twice.'
        : null,
    );
  }

  protected checkAgain(): void {
    void this.pending.lookUp(this.unanswered()!.save);
  }

  private sayFiguresSaved(answer: PrintAgain, eventIds: readonly string[]): void {
    const typed = answer.plates.filter((plate) => plate.is_ticked);
    const what =
      typed.length === 1 && answer.plates.length > 1
        ? plateTitle(typed[0])
        : `revision ${answer.revision.label}`;
    const api = this.api;
    const toasts = this.toasts;
    const memory = this.memory;

    toasts.success(`Estimate saved for ${what}`, {
      action:
        eventIds.length > 0
          ? {
              label: 'Undo',
              run: async () => {
                try {
                  for (const eventId of eventIds) {
                    await firstValueFrom(
                      api.post('/api/v1/imports/figure-events/{event_id}/undo', {
                        path: { event_id: eventId },
                        idempotencyKey: `undo-${eventId}`,
                      }),
                    );
                  }

                  memory.noteStored();
                  toasts.success('The figures from before are back');
                } catch {
                  toasts.error('Couldn’t undo this');
                }
              },
            }
          : undefined,
    });
  }

  /** After a lost answer the same button sends the same request again, with the same key. */
  protected async add(): Promise<void> {
    const held = this.isSaving() ? null : (this.unanswered() ?? this.newAdd());

    if (held?.action !== 'add') {
      return;
    }

    this.isSaving.set(true);
    this.surface.setSaving(true);
    this.addProblem.set(null);

    const end = await held.save.send();

    this.isSaving.set(false);
    this.surface.setSaving(false);

    if (!end) {
      this.showUnsettled(held);
    }
  }

  private newAdd(): UnsettledSave | null {
    const answer = this.answer();

    if (!answer || !this.canAdd()) {
      return null;
    }

    const body = { wish: this.wish(), basis: answer.basis };

    return this.start(this.addKey.keyFor(body), { action: 'add', body }, answer);
  }

  /** Also after the drawer was closed without an answer: then a message says how it ended. */
  private addEnded(end: SaveEnd<unknown>, answer: PrintAgain): boolean {
    const isOpen = this.surface.isOpen();

    this.unanswered.set(null);
    this.addProblem.set(null);

    if (end.kind === 'done' || end.kind === 'removed') {
      this.addKey.reset();
      // Adding stores the typed figures too.
      this.memory.noteStored();

      if (isOpen) {
        this.added.set({ answer, plates: answer.plates.filter((one) => one.is_ticked).length });
      } else {
        this.toasts.success('Added to your planning list');
      }

      return true;
    }

    const { problem } = end;

    // A key that was closed or refused for good can't be sent again.
    if (end.kind === 'closed' || problem.isAboutKey) {
      this.addKey.reset();
    }

    if (!isOpen) {
      this.toasts.error(`Not added to your planning list. ${problem.detail}`);
    } else if (problem.code === 'changed_meanwhile') {
      this.isStale.set(true);
      this.ask();
    } else {
      this.addProblem.set(`Not added. ${problem.detail}`);
      this.ask();
    }

    return false;
  }

  protected whenText(value: string): string {
    return formatWhen(value, Date.now())?.text ?? 'Unknown';
  }

  // --- The address --------------------------------------------------------------------------------

  /** The spool of the address goes on the first line, once the lines are known. */
  private takeAddressSpool(answer: PrintAgain): void {
    const spool = this.addressSpool;
    const line = answer.lines[0];

    this.addressSpool = null;

    if (spool && line && answer.lines.length === 1) {
      const key = lineKey(line.plate_id, line.channel);
      const spools = { ...this.choices().spools, [key]: spool };

      // What the address brought isn't a change.
      this.started.spools = spools;
      this.choices.update((choices) => ({ ...choices, spools }));
    }
  }

  /** `rev`, `copies` and, with one line, the spool. Never typed figures or an OK. */
  private addressQuery(): Record<string, string> {
    const { revisionId, copies, spools } = this.choices();
    const chosen = Object.values(spools);
    const query: Record<string, string> = {};

    if (revisionId) {
      query['rev'] = revisionId;
    }

    if (copies > 1) {
      query['copies'] = String(copies);
    }

    if (chosen.length === 1 && (this.answer()?.lines.length ?? 0) <= 1) {
      query['spool'] = chosen[0];
    }

    return query;
  }

  private writeAddress(): void {
    const tree = this.router.createUrlTree([modelLinks.printAgain(this.modelId)], {
      queryParams: this.addressQuery(),
    });

    // Only the address bar: navigating would open the drawer anew.
    history.replaceState(history.state, '', this.router.serializeUrl(tree));
  }
}

function without<Value>(record: Record<string, Value>, key: string): Record<string, Value> {
  const copy = { ...record };

  delete copy[key];

  return copy;
}
