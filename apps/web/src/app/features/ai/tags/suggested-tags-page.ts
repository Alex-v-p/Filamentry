import { BreakpointObserver } from '@angular/cdk/layout';
import { DOCUMENT, Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { firstValueFrom, map } from 'rxjs';

import { aiLinks } from '../../../core/ai/ai-links';
import { AiState } from '../../../core/ai/ai-state';
import { RunFollow, pendingRun } from '../../../core/ai/run-follow';
import { ApiClient } from '../../../core/api/api-client';
import { keepFresh } from '../../../core/data/freshness';
import { createResource } from '../../../core/data/resource';
import { choiceFilter, pageFilter, urlFilters } from '../../../core/data/url-filters';
import { formatDate } from '../../../core/format/instant';
import { withAnswerLimit } from '../../../core/saves/answer-limit';
import { SaveActions } from '../../../core/saves/save-actions';
import { Connection } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import {
  EmptyState,
  LoadContent,
  LoadSkeleton,
  LoadState,
  ShowNew,
} from '../../../shared/ui/feedback';
import { Pager, SelectionBar, TagList, createSelection } from '../../../shared/ui/lists';
import { DemoMark, SampleMark } from '../../../shared/ui/numbers';
import { MenuEntry, PhoneForm, Surfaces, focusPage, openMenu } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { modelLinks } from '../../models/data/model-links';
import { askQuestion } from '../../models/states/question-dialog';
import { CHANGE_LIMIT, changeTags } from './change-tags-dialog';
import { openSuggestTagsDialog } from './suggest-tags-dialog';
import { SuggestionRow } from './suggestion-row';
import type { SuggestionTarget } from './suggestion-target';
import { TagActions } from './tag-actions';
import { RunRow, TagRuns, stopWords } from './tag-runs';
import {
  DecisionResult,
  ModelSuggestions,
  SuggestionView,
  TAG_VIEWS,
  TagDecision,
  alreadyDecided,
  canUndo,
  decisionError,
  decisionText,
  evidenceText,
  holdNewSuggestions,
} from './tag-words';

const PAGE_SIZE = 20;
const SELECTION_LIMIT = 200;
const VIEWS: readonly SuggestionView[] = ['review', 'ai', 'rules', 'rejected', 'added'];

interface ShownSuggestions {
  page: number;
  view: SuggestionView;
  ids: ReadonlySet<string>;
}

interface Receipt {
  result: DecisionResult;
  text: string;
  undo: boolean;
}

@Component({
  selector: 'app-suggested-tags-page',
  imports: [
    Button,
    DemoMark,
    EmptyState,
    LoadContent,
    LoadSkeleton,
    LoadState,
    Pager,
    RouterLink,
    SampleMark,
    SelectionBar,
    ShowNew,
    SuggestionRow,
    TagList,
  ],
  templateUrl: './suggested-tags-page.html',
  host: { class: 'col g16 min-w-0' },
})
export class SuggestedTagsPage {
  private readonly document = inject(DOCUMENT);
  private readonly api = inject(ApiClient);
  private readonly ai = inject(AiState);
  private readonly connection = inject(Connection);
  private readonly follower = inject(RunFollow);
  private readonly route = inject(ActivatedRoute);
  private readonly saves = inject(SaveActions);
  private readonly surfaces = inject(Surfaces);
  private readonly toasts = inject(Toasts);
  private readonly tags = inject(TagActions);

  protected readonly runs = inject(TagRuns);
  protected readonly phone = inject(PhoneForm).isPhone;
  protected readonly narrow = toSignal(
    inject(BreakpointObserver)
      .observe('(width < 600px)')
      .pipe(map(({ matches }) => matches)),
    { requireSync: true },
  );
  protected readonly offline = this.connection.isOffline;
  protected readonly library = aiLinks.library;
  protected readonly modelLink = modelLinks.model;
  protected readonly evidenceText = evidenceText;
  protected readonly date = formatDate;
  protected readonly stopWords = stopWords;
  protected readonly changeLimit = CHANGE_LIMIT;
  protected readonly suggestionWords = { one: 'suggestion', many: 'suggestions' };

  protected readonly filters = urlFilters({
    show: choiceFilter(VIEWS, 'review'),
    page: pageFilter(),
  });

  protected readonly view = this.filters.values;
  protected readonly list = createResource({
    params: () => ({ ...this.view(), restored: this.connection.restored() }),
    load: ({ show, page }) =>
      withAnswerLimit(
        this.api.get('/api/v1/ai/tag-suggestions', {
          query: { show, limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE },
        }),
      ),
    keepPrevious: true,
  });

  protected readonly blocked = computed(() => this.offline() || this.list.outdated());

  protected readonly tabs = computed(() => {
    const counts = this.list.data()?.counts;
    const showAdded = !!counts?.added || this.ai.settings.data()?.accept_ai_tags;
    return VIEWS.filter((one) => one !== 'added' || showAdded).map((key) => ({
      key,
      label: TAG_VIEWS[key],
      count: counts?.[key],
    }));
  });

  private readonly seen = signal<ShownSuggestions | null>(null);
  private readonly removed = signal<ReadonlySet<string>>(new Set());
  private readonly locked = signal<ReadonlySet<string>>(new Set());
  private readonly receipts = signal<ReadonlyMap<string, Receipt[]>>(new Map());
  private readonly lastModels = signal<ModelSuggestions[]>([]);
  protected readonly errors = signal<ReadonlyMap<string, string>>(new Map());
  protected readonly selection = createSelection({ query: () => this.view().show });
  protected readonly selectingAll = signal(false);
  protected readonly selectionLimit = signal(false);
  private readonly selectedDetails = new Map<string, SuggestionTarget>();
  private readonly changeDrafts = new Map<string, string>();

  protected readonly review = computed(
    () =>
      this.view().show === 'review' || this.view().show === 'ai' || this.view().show === 'rules',
  );
  protected readonly selectable = computed(() => this.view().show !== 'rejected');
  protected readonly selectedBusy = computed(() =>
    [...this.selection.ids()].some((id) => this.tags.busy(id)),
  );
  protected readonly showBoxes = computed(
    () => this.selectable() && (!this.narrow() || this.selection.selecting()),
  );

  protected readonly models = computed(() => {
    const list = this.list.data()?.items ?? [];
    const seen = this.seen();
    const held = seen && this.review() ? holdNewSuggestions(list, seen.ids) : list;
    const visible = held.map((model) => ({
      ...model,
      suggestions: this.locked().has(model.model_id)
        ? []
        : model.suggestions.filter((tag) => !this.removed().has(tag.id)),
    }));
    const present = new Set(visible.map((model) => model.model_id));

    return [
      ...visible,
      ...this.lastModels().filter((model) => !present.has(model.model_id)),
    ].filter(
      (model) =>
        model.suggestions.length ||
        this.receipts().has(model.model_id) ||
        this.locked().has(model.model_id),
    );
  });

  protected readonly newCount = computed(() => {
    const seen = this.seen();

    if (!this.review() || !seen) {
      return 0;
    }

    const suggestions = (this.list.data()?.items ?? []).flatMap((model) => model.suggestions);

    return suggestions.filter((tag) => !seen.ids.has(tag.id)).length;
  });

  protected readonly pageIds = computed(() =>
    this.models().flatMap((model) =>
      model.suggestions.filter((tag) => !tag.changed_since).map((tag) => tag.id),
    ),
  );

  protected readonly progress = signal<RunRow | null>(null);
  private readonly currentRun = computed(() => {
    const listed = this.list.data()?.run;
    const started = this.runs.lastStarted();

    const progress = this.progress();
    const completed = progress?.status === 'succeeded' && progress.done === progress.total;

    return started && pendingRun(started) ? started : (listed ?? (completed ? progress : null));
  });

  private readonly followedId = computed(() => {
    const run = this.currentRun();
    const progress = this.progress();

    return run && pendingRun(run) && !(progress?.id === run.id && !pendingRun(progress))
      ? run.id
      : null;
  });

  private readonly query = toSignal(this.route.queryParamMap);
  private readonly directForm = signal(false);

  constructor() {
    keepFresh(this.list);

    let previousChange = this.tags.changed();
    effect(() => {
      const current = this.tags.changed();

      if (current !== previousChange) {
        previousChange = current;
        untracked(() => this.list.reload());
      }
    });

    effect(() => {
      const reopened = this.tags.reopened();
      if (reopened.length) {
        untracked(() => this.revealUndone(reopened));
      }
    });

    effect(() => {
      const current = this.view();
      const answer = this.list.data();

      if (!answer || this.list.outdated() || answer.offset !== (current.page - 1) * PAGE_SIZE) {
        return;
      }

      untracked(() => this.rememberPage(current.show, current.page, answer.items));
    });

    effect((onCleanup) => {
      const id = this.followedId();

      if (!id) {
        return;
      }

      const subscription = this.follower.details(id).subscribe((latest) => {
        if (latest) {
          this.progress.set(latest);

          if (!pendingRun(latest)) {
            if (this.runs.lastStarted()?.id === latest.id) {
              this.runs.lastStarted.set(null);
            }

            this.list.reload();
          }
        }
      });

      onCleanup(() => subscription.unsubscribe());
    });

    effect(() => {
      if (this.query()?.get('suggest') === '1' && !this.directForm() && !this.offline()) {
        untracked(() => this.openSuggest());
      }
    });
  }

  private rememberPage(show: SuggestionView, page: number, models: ModelSuggestions[]): void {
    const previous = this.seen();

    if (!previous || previous.page !== page || previous.view !== show) {
      const ids = new Set(models.flatMap((model) => model.suggestions.map((tag) => tag.id)));
      this.seen.set({ page, view: show, ids });
      this.lastModels.set([]);
      this.receipts.set(new Map());
      this.locked.set(new Set());
      this.removed.set(new Set());
      this.errors.set(new Map());
    }

    for (const model of models) {
      for (const tag of model.suggestions) {
        this.selectedDetails.set(tag.id, { model, tag });
      }
    }

    const total = this.list.data()?.total;
    if (
      page > 1 &&
      total !== undefined &&
      (page - 1) * PAGE_SIZE >= total &&
      !this.lastModels().length
    ) {
      void this.filters.replace({ page: Math.max(1, Math.ceil(total / PAGE_SIZE)) });
    }
  }

  protected changeView(show: SuggestionView): void {
    if (show === this.view().show) {
      return;
    }

    this.selectionLimit.set(false);
    this.selectedDetails.clear();
    void this.filters.set({ show });
  }

  protected stepFailed(): void {
    const retry = this.filters.undoStep();

    if (retry) {
      this.toasts.error('The suggestions didn’t load.', {
        action: { label: 'Try again', run: retry },
      });
    }
  }

  protected pageChanged(): void {
    focusPage(this.document);
  }

  protected reveal(): void {
    const { show, page } = this.view();
    const models = this.list.data()?.items ?? [];
    const ids = new Set(models.flatMap((model) => model.suggestions.map((tag) => tag.id)));
    this.seen.set({ page, view: show, ids });
    focusPage(this.document);
  }

  protected openSuggest(event?: Event): void {
    if (this.offline() || this.directForm()) {
      return;
    }

    this.directForm.set(true);
    const origin = event?.currentTarget as HTMLElement | undefined;
    const surface = openSuggestTagsDialog(
      this.surfaces,
      { addressed: this.phone() || !event, neverLookedAt: this.list.data()?.never_looked_at },
      origin,
    );

    void surface.closed.then(() => this.directForm.set(false));
  }

  protected firstRun(event: Event): void {
    this.runs.start(
      { model_ids: null, with_rules: true, with_ai: this.runs.offersAi() },
      this.origin(event),
    );
  }

  protected displayedRun(): RunRow | null {
    const current = this.currentRun();
    const progress = this.progress();
    const shown = current && progress?.id === current.id ? progress : current;

    return shown?.status === 'cancelled' && shown.stop_reason === 'cancelled' ? null : shown;
  }

  protected runCommand(run: RunRow, event: Event): void {
    const command = run.button === 'try_again' ? 'retry' : run.button;

    if (run.id && command !== 'details') {
      this.runs.command(command, run.id, event.currentTarget as HTMLElement);
    }
  }

  protected lookAgain(model: ModelSuggestions, origin: HTMLElement): void {
    this.runs.start(
      { model_ids: [model.model_id], with_rules: true, with_ai: this.runs.offersAi() },
      origin,
    );
  }

  protected lock(model: ModelSuggestions, event: Event): void {
    if (this.blocked() || this.locked().has(model.model_id)) {
      return;
    }

    const about = event.currentTarget as HTMLElement;
    void this.saves.run({
      doing: 'keeping your own tags',
      notDone: 'Couldn’t change the suggestions.',
      about,
      send: (idempotencyKey) =>
        this.api.put('/api/v1/library/models/{model_id}/own-tags', {
          path: { model_id: model.model_id },
          body: { own_tags_only: true },
          idempotencyKey,
        }),
      done: () => {
        this.keepModel(model);
        this.locked.update((ids) => new Set([...ids, model.model_id]));
        this.selection.finishAction(
          [],
          model.suggestions.map((tag) => tag.id),
        );
        this.tags.refresh();

        return {
          text: 'Keeping your own tags',
          undo: {
            doing: 'allowing suggestions',
            notDone: 'Couldn’t change the suggestions.',
            send: (idempotencyKey) =>
              this.api.put('/api/v1/library/models/{model_id}/own-tags', {
                path: { model_id: model.model_id },
                body: { own_tags_only: false },
                idempotencyKey,
              }),
            done: () => {
              this.locked.update((ids) => new Set([...ids].filter((id) => id !== model.model_id)));
              this.tags.refresh();
              return { text: 'Suggestions allowed' };
            },
          },
        };
      },
    });
  }

  protected allowAgain(id: string, event: Event): void {
    this.tags.allowAgain(id, event.currentTarget as HTMLElement);
  }

  protected busy(id: string): boolean {
    return this.tags.busy(id);
  }

  protected modelReceipts(id: string): Receipt[] {
    return this.receipts().get(id) ?? [];
  }

  protected undo(receipt: Receipt, event: Event): void {
    const suggestion = receipt.result.suggestion;

    if (suggestion) {
      this.tags.decide([{ suggestion_id: suggestion.id, decision: 'undo' }], this.origin(event));
    }
  }

  private revealUndone(reopened: readonly string[]): void {
    const confirmed = new Set(reopened);
    const receipts = new Map<string, Receipt[]>();
    const originals = new Set(reopened);
    const seen = this.seen();

    for (const [modelId, choices] of this.receipts()) {
      const left = choices.filter((receipt) => {
        if (receipt.result.suggestion && confirmed.has(receipt.result.suggestion.id)) {
          originals.add(receipt.result.suggestion_id);
          return false;
        }

        return true;
      });

      if (left.length) {
        receipts.set(modelId, left);
      }
    }

    if (seen) {
      this.seen.set({ ...seen, ids: new Set([...seen.ids, ...confirmed]) });
    }

    this.receipts.set(receipts);
    this.removed.update((ids) => new Set([...ids].filter((id) => !originals.has(id))));
  }

  protected decide(decisions: TagDecision[], about?: HTMLElement, bulk = false): void {
    if (this.blocked()) {
      return;
    }

    const startedOn = this.view();
    const visible = new Set(this.models().map((model) => model.model_id));
    const targets = new Map(
      decisions.map((one) => [one.suggestion_id, this.selectedDetails.get(one.suggestion_id)]),
    );
    this.tags.decide(decisions, about, (results) => {
      for (const result of results) {
        if (!result.error_code || alreadyDecided(result.error_code)) {
          this.changeDrafts.delete(result.suggestion_id);
        }
      }

      if (startedOn.show !== this.view().show || startedOn.page !== this.view().page) {
        return;
      }

      const changed = new Set<string>();
      const failed: string[] = [];
      const errors = new Map(this.errors());

      for (const result of results) {
        const target = targets.get(result.suggestion_id);
        const decision = decisions.find((one) => one.suggestion_id === result.suggestion_id);

        if (result.error_code) {
          errors.set(result.suggestion_id, decisionError(result.error_code));
          if (!alreadyDecided(result.error_code)) {
            failed.push(result.suggestion_id);
            continue;
          }
        }

        changed.add(result.suggestion_id);
        if (target && decision && visible.has(target.model.model_id)) {
          this.keepModel(target.model);
          const receipt = {
            result,
            text: result.error_code
              ? decisionError(result.error_code)
              : decisionText(result, decision),
            undo: canUndo(result, decision.decision),
          };
          const next = new Map(this.receipts());
          next.set(target.model.model_id, [...(next.get(target.model.model_id) ?? []), receipt]);
          this.receipts.set(next);
        }
      }

      this.errors.set(errors);
      this.removed.update((ids) => new Set([...ids, ...changed]));
      this.selection.finishAction(bulk ? failed : [], [...changed]);
    });
  }

  private keepModel(model: ModelSuggestions): void {
    this.lastModels.update((models) =>
      models.some((one) => one.model_id === model.model_id)
        ? models
        : [...models, { ...model, suggestions: [] }],
    );
  }

  protected toggle(id: string): void {
    if (this.blocked()) {
      return;
    }

    this.selection.start();
    if (this.selection.ids().has(id) || this.selection.count() < SELECTION_LIMIT) {
      this.selection.toggle(id, this.pageIds());
    } else {
      this.selectionLimit.set(true);
    }
  }

  protected async selectAll(): Promise<void> {
    if (this.selectingAll() || this.blocked()) {
      return;
    }

    this.selection.start();
    const pageIds = this.pageIds();
    const selected = this.selection.ids();

    if (pageIds.some((id) => !selected.has(id))) {
      const ids = new Set([...selected, ...pageIds]);
      this.selection.selectAll([...ids].slice(0, SELECTION_LIMIT));
      this.selectionLimit.set(ids.size > SELECTION_LIMIT);
      return;
    }

    const show = this.view().show;
    const picked: SuggestionTarget[] = [];
    let offset = 0;
    this.selectingAll.set(true);

    try {
      while (picked.length <= SELECTION_LIMIT) {
        const answer = await firstValueFrom(
          withAnswerLimit(
            this.api.get('/api/v1/ai/tag-suggestions', {
              query: { show, offset, limit: SELECTION_LIMIT },
            }),
          ),
        );

        for (const model of answer.items) {
          for (const tag of model.suggestions) {
            if (!tag.changed_since) {
              picked.push({ model, tag });
            }
          }
        }

        offset += answer.items.length;
        if (offset >= answer.total || !answer.items.length) {
          break;
        }
      }

      if (this.view().show !== show || (this.narrow() && !this.selection.selecting())) {
        return;
      }

      const first = picked.slice(0, SELECTION_LIMIT);
      for (const target of first) {
        this.selectedDetails.set(target.tag.id, target);
      }

      this.selection.selectAll(first.map(({ tag }) => tag.id));
      this.selectionLimit.set(picked.length > SELECTION_LIMIT);
    } catch {
      this.toasts.error('Couldn’t select the tags.');
    } finally {
      this.selectingAll.set(false);
    }
  }

  protected bulkDecision(decision: 'accept' | 'reject', origin: HTMLElement): void {
    this.decide(
      [...this.selection.ids()].map((suggestion_id) => ({ decision, suggestion_id })),
      origin,
      true,
    );
  }

  protected async change(origin: HTMLElement): Promise<void> {
    if (
      this.blocked() ||
      this.selectedBusy() ||
      !this.selection.count() ||
      this.selection.count() > CHANGE_LIMIT
    ) {
      return;
    }

    const targets = [...this.selection.ids()].flatMap((id) => this.selectedDetails.get(id) ?? []);
    const decisions = await changeTags(this.surfaces, targets, this.changeDrafts, origin);

    if (decisions) {
      for (const decision of decisions) {
        if (decision.decision === 'change' && decision.tag != null) {
          this.changeDrafts.set(decision.suggestion_id, decision.tag);
        } else {
          this.changeDrafts.delete(decision.suggestion_id);
        }
      }

      this.decide(decisions, origin, true);
    }
  }

  protected async automatic(
    action: 'undo' | 'keep',
    ids: string[],
    origin: HTMLElement,
  ): Promise<void> {
    if (this.blocked() || !ids.length || ids.some((id) => this.tags.busy(id))) {
      return;
    }

    if (action === 'undo' && ids.length > 1) {
      const confirm = await askQuestion(
        this.surfaces,
        {
          title: `Undo all ${ids.length} tags?`,
          text: 'The tags will be removed and won’t be suggested again for these models.',
          confirm: 'Undo tags',
          keep: 'Cancel',
        },
        origin,
      );

      if (!confirm) {
        return;
      }
    }

    this.tags.automatic(action, ids, origin, () => this.selection.finishAction([], ids));
  }

  protected origin(event: Event): HTMLElement {
    return event.currentTarget as HTMLElement;
  }

  protected selectedIds(): string[] {
    return [...this.selection.ids()];
  }

  protected phoneActions(origin: HTMLElement): void {
    const entries: MenuEntry[] = this.review()
      ? [
          { text: 'Accept', run: () => this.bulkDecision('accept', origin) },
          {
            text: 'Change tags',
            unavailable:
              this.selection.count() > CHANGE_LIMIT
                ? 'Select 20 tags or fewer to change them'
                : undefined,
            run: () => void this.change(origin),
          },
          { text: 'Reject', run: () => this.bulkDecision('reject', origin) },
        ]
      : [
          { text: 'Undo tags', run: () => void this.automatic('undo', this.selectedIds(), origin) },
          {
            text: 'Keep as mine',
            run: () => void this.automatic('keep', this.selectedIds(), origin),
          },
        ];

    openMenu(this.surfaces, { title: 'Actions', origin, entries });
  }
}
