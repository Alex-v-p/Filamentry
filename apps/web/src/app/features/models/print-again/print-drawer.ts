/**
 * Print again and Plan a print (D2). Shows the server's answer to what is chosen and asks again
 * 400 ms after the last change. The drawer works out no grams, state or "enough" itself, and
 * nothing in it starts a print.
 */
import { DOCUMENT } from '@angular/common';
import { Component, DestroyRef, computed, effect, inject, signal, untracked } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { Observable, Subscription, firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { RequestKey } from '../../../core/api/idempotency';
import { ApiProblem } from '../../../core/api/problem';
import { Connection } from '../../../core/shell/connection';
import { gramsMistake, tidyTime, timeMistake } from '../../../shared/estimate/estimate-values';
import { durationText } from '../../../shared/ui/forms/values/duration-text';
import { gramsText } from '../../../shared/ui/forms/values/grams-text';
import { Button } from '../../../shared/ui/button/button';
import { Note } from '../../../shared/ui/feedback';
import { formatGramsAmount, formatWhen } from '../../../shared/ui/numbers';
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
  plateKey,
  startChoices,
  wishOf,
} from './print-choices';
import { PrintMemory } from './print-memory';
import type {
  CheckedLine,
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
  grams,
  needWords,
  optionWords,
  plateTitle,
  sinceWords,
  spoolName,
  timeRows,
  verdictWords,
} from './print-words';

const DEBOUNCE_MS = 400;

const REFRESH_MS = 60_000;

const MOST_LINES = 16;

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
  imports: [Button, Note, PrintFilesBlock, RouterLink, SurfaceFrame, SurfaceMain, SurfaceOther],
  templateUrl: './print-drawer.html',
})
export class PrintDrawer {
  protected readonly surface = injectSurface<PrintAgainData>();

  private readonly modelId = this.surface.data.modelId;

  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly results = inject(PrintResultForms);

  private readonly memory = inject(PrintMemory);

  private readonly document = inject(DOCUMENT);

  protected readonly connection = inject(Connection);

  private readonly kept = this.memory.take(this.modelId);

  private readonly started: Choices = this.kept?.started ?? startChoices(this.surface.data.query);

  protected readonly choices = signal<Choices>(
    this.kept?.choices ?? startChoices(this.surface.data.query),
  );

  protected readonly answer = signal<PrintAgain | null>(null);

  /** What the answer was asked for, to know whether it is the newest one. */
  private readonly answeredFor = signal('');

  protected readonly problem = signal<string | null>(null);

  /** Something changed elsewhere (M42.20): nothing is added until the owner has looked again. */
  protected readonly isStale = signal(false);

  protected readonly isSaving = signal(false);

  protected readonly added = signal<{ answer: PrintAgain; plates: number } | null>(null);

  protected readonly addProblem = signal<string | null>(null);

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
    if (this.added()) {
      return null;
    }

    const answer = this.answer();
    const choices = this.choices();
    const chosenSpool = Object.values(choices.spools).at(-1);
    const spool = answer?.spool_choices
      .flatMap((line) => line.options)
      .find((option) => option.spool.spool_id === chosenSpool);

    return closingSentence(choices, this.started, {
      revision: answer?.revision.label ?? '',
      spool: spool?.spool.label ?? null,
    });
  });

  protected readonly extraChoice = computed<ExtraChoice | null>(() => {
    const choices = this.choices();

    return hasTypedFigures(choices) && !hasMistake(choices)
      ? { label: 'Save figures', run: () => this.saveFigures() }
      : null;
  });

  protected readonly canAdd = computed(
    () =>
      !!this.answer()?.can_add &&
      !this.isWaiting() &&
      !this.isStale() &&
      !hasMistake(this.choices()) &&
      !this.connection.isOffline(),
  );

  protected readonly canSave = computed(
    () =>
      !this.isWaiting() &&
      !hasMistake(this.choices()) &&
      !this.connection.isOffline() &&
      !!this.answer(),
  );

  protected readonly hasTyped = computed(() => hasTypedFigures(this.choices()));

  protected readonly times = computed(() => {
    const times = (this.added()?.answer ?? this.answer())?.times;

    return times ? timeRows(times, Date.now()) : [];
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
    grams,
    needWords,
    plateTitle,
    spoolName,
    stateWords,
    verdictLines,
    verdictWords,
    from: FIGURES_FROM,
  };

  protected readonly mostCopies = MOST_COPIES;

  constructor() {
    this.askAfterChanges();
    this.keepFormsOpen();
    this.refreshWhileVisible();

    inject(DestroyRef).onDestroy(() => {
      clearTimeout(this.timer);
      this.request?.unsubscribe();
    });
  }

  // --- Asking -------------------------------------------------------------------------------------

  protected ask(): void {
    const text = untracked(this.wishText);

    clearTimeout(this.timer);
    // A later question drops the earlier one, so an old answer never arrives after it.
    this.request?.unsubscribe();
    this.request = this.post(untracked(this.wish)).subscribe({
      next: (answer) => {
        this.answer.set(answer);
        this.answeredFor.set(text);
        this.problem.set(null);
        this.takeAddressSpool(answer);
      },
      error: (problem: ApiProblem) => this.problem.set(problem.detail),
    });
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
      if (this.document.visibilityState !== 'visible' || this.isWaiting() || this.added()) {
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
          this.answer.set(answer);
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
          if (isTyped || isNewColour || (needsGrams && plate.figures === null)) {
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

  protected isFormOpen(plate: PrintPlate): boolean {
    return this.openForms().has(plateKey(plate.plate_id));
  }

  protected openForm(plate: PrintPlate): void {
    this.openForms.update((open) => new Set(open).add(plateKey(plate.plate_id)));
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

  protected spoolText(line: CheckedLine): string {
    const need = line.need_g ? ` needs ${grams(line.need_g)} with spare` : '';

    return (
      line.spools
        .map((one) => {
          const free = formatGramsAmount(one.free_g, 'free');
          const copies =
            one.copies > 0 && this.answer()!.copies > 1 ? `, ${one.copies} copies` : '';

          return `${spoolName(one.spool)}${free ? `, ${free} free` : ''}${copies}`;
        })
        .join(' and ') + need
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

  protected approve(row: LineRow, isApproved: boolean): void {
    const approved = { ...this.choices().approved };
    const spools = { ...this.choices().spools };

    if (isApproved) {
      approved[row.key] = true;
      this.change({ approved });
    } else {
      // "Keep black": the spool the app proposes comes back.
      delete approved[row.key];
      delete spools[row.key];
      this.change({ approved, spools });
    }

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
        this.change({
          spools: { ...this.choices().spools, [row.key]: result.picked },
          approved: without(this.choices().approved, row.key),
        });
        this.writeAddress();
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
        const short = this.answer()!.lines.find((line) => line.verdict === 'too_little');

        if (short && change.spool) {
          const key = lineKey(short.plate_id, short.channel);

          this.change({ spools: { ...this.choices().spools, [key]: change.spool.spool_id } });
          this.writeAddress();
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

    this.memory.keep(this.modelId, { choices: this.choices(), started: this.started });
    void this.surface.closed.then(async () => {
      await open();
      await router.navigate([link], { queryParams });
    });
    this.surface.close();
  }

  protected useFigures(need: Need): void {
    const plate = this.answer()!.plates.find((one) => one.plate_id === need.plate_id);
    const id = plate?.figures?.summary.estimate_id;

    if (id) {
      this.send(
        this.api.post('/api/v1/imports/figures/{estimate_id}/use', {
          path: { estimate_id: id },
          idempotencyKey: this.figuresKey.keyFor(['use', id]),
        }),
        'These figures are in use',
      );
    }
  }

  protected confirmFigures(plate: PrintPlate): void {
    const figures = plate.figures!;
    const id = figures.summary.estimate_id;

    this.send(
      this.api.post('/api/v1/imports/figures/{estimate_id}/confirm', {
        path: { estimate_id: id },
        body: { outcome_key: figures.outcome_key, also: [] },
        idempotencyKey: this.figuresKey.keyFor(['confirm', id, figures.outcome_key]),
      }),
      'Estimate confirmed',
    );
  }

  private send(call: Observable<unknown>, message: string): void {
    this.isSaving.set(true);
    call.subscribe({
      next: () => {
        this.isSaving.set(false);
        this.figuresKey.reset();
        this.toasts.success(message);
        this.ask();
      },
      error: (problem: ApiProblem) => {
        this.isSaving.set(false);
        this.addProblem.set(problem.detail);
        this.ask();
      },
    });
  }

  /** True when the figures are saved, so that the closing question may let the drawer go. */
  protected async saveFigures(): Promise<boolean> {
    const answer = this.answer();

    if (!answer || !this.canSave()) {
      return false;
    }

    const body = { wish: this.wish(), figures_basis: answer.figures_basis };

    this.isSaving.set(true);

    try {
      const saved = await firstValueFrom(
        this.api.post('/api/v1/catalogue/models/{model_id}/print-again/figures', {
          path: { model_id: this.modelId },
          body,
          idempotencyKey: this.figuresKey.keyFor(body),
        }),
      );

      this.figuresKey.reset();
      this.sayFiguresSaved(answer, saved.event_ids);
      this.openForms.set(new Set());
      this.change({ typed: {}, times: {}, added: {} });
      this.ask();

      return true;
    } catch (error) {
      const problem = error as ApiProblem;

      this.addProblem.set(
        problem.code === 'changed_meanwhile'
          ? 'This changed while you were typing. Check your figures.'
          : problem.isConnectionProblem
            ? 'No answer. It may have worked.'
            : problem.detail,
      );
      this.ask();

      return false;
    } finally {
      this.isSaving.set(false);
    }
  }

  private sayFiguresSaved(answer: PrintAgain, eventIds: readonly string[]): void {
    const typed = answer.plates.filter((plate) => plate.is_ticked);
    const what =
      typed.length === 1 && answer.plates.length > 1
        ? plateTitle(typed[0])
        : `revision ${answer.revision.label}`;
    const api = this.api;
    const toasts = this.toasts;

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

                  toasts.success('The figures from before are back');
                } catch {
                  toasts.error('Couldn’t undo this');
                }
              },
            }
          : undefined,
    });
  }

  protected add(): void {
    const answer = this.answer();

    if (!answer || !this.canAdd() || this.isSaving()) {
      return;
    }

    const body = { wish: this.wish(), basis: answer.basis };

    this.isSaving.set(true);
    this.surface.setSaving(true);
    this.addProblem.set(null);
    this.api
      .post('/api/v1/catalogue/models/{model_id}/print-again/plan-item', {
        path: { model_id: this.modelId },
        body,
        // The same request keeps its key, so a retry or a lost answer adds nothing twice.
        idempotencyKey: this.addKey.keyFor(body),
      })
      .subscribe({
        next: () => {
          this.isSaving.set(false);
          this.surface.setSaving(false);
          this.added.set({ answer, plates: answer.plates.filter((one) => one.is_ticked).length });
        },
        error: (problem: ApiProblem) => {
          this.isSaving.set(false);
          this.surface.setSaving(false);

          if (problem.code === 'changed_meanwhile') {
            this.isStale.set(true);
            this.ask();
          } else {
            this.addProblem.set(
              problem.isConnectionProblem
                ? 'No answer. It may have worked. Press “Add to plan” again, nothing is added twice.'
                : `Not added. ${problem.detail}`,
            );
            this.ask();
          }
        },
      });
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
