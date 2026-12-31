import { LiveAnnouncer } from '@angular/cdk/a11y';
import { DOCUMENT, Location, NgTemplateOutlet } from '@angular/common';
import {
  Component,
  DestroyRef,
  ElementRef,
  ViewEncapsulation,
  afterRenderEffect,
  computed,
  inject,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { NavigationEnd, NavigationStart, Router, RouterLink } from '@angular/router';
import {
  Observable,
  Subscription,
  catchError,
  exhaustMap,
  firstValueFrom,
  of,
  throwError,
  timer,
} from 'rxjs';

import {
  aiLinks,
  allowedQuestionFilter,
  answerActionLabel,
  answerLink,
} from '../../../core/ai/ai-links';
import { AiState } from '../../../core/ai/ai-state';
import { Ask, Question, QuestionRequest, QuestionSubject } from '../../../core/ai/ask';
import { followRun, pendingRun } from '../../../core/ai/run-follow';
import { ApiClient } from '../../../core/api/api-client';
import { ApiProblem } from '../../../core/api/problem';
import { Clock } from '../../../core/format/clock';
import { formatDate, formatDateTime, localDay } from '../../../core/format/instant';
import { ServerClock } from '../../../core/format/server-clock';
import { withAnswerLimit } from '../../../core/saves/answer-limit';
import { PendingSaves } from '../../../core/saves/pending-saves';
import type { TrackedSave } from '../../../core/saves/tracked-save';
import { Connection } from '../../../core/shell/connection';
import { ShellSearch } from '../../../core/shell/shell-search';
import { Viewport } from '../../../core/shell/viewport';
import { Button } from '../../../shared/ui/button/button';
import { Icon } from '../../../shared/ui/icon/icon';
import { SampleMark } from '../../../shared/ui/numbers/sample-mark';
import {
  PickListState,
  SurfaceHistory,
  Surfaces,
  UnsavedChanges,
  openPickList,
} from '../../../shared/ui/surface';
import { ChangeForm } from '../changes/change-form';
import { AnswerLine } from './answer-line';
import { keptSubject, questionMessage } from './answer-words';
import { PrintCheckView } from './print-check';
import { printCheckTitle, printHasEnded } from './print-check-words';
import { WrittenAnswer } from './written-answer';

interface AnswerHistory {
  answerOrigin?: string;
  subject?: QuestionSubject | null;
  isChosen?: boolean;
}

@Component({
  selector: '[appAnswerPanel]',
  imports: [
    AnswerLine,
    Button,
    ChangeForm,
    Icon,
    NgTemplateOutlet,
    PrintCheckView,
    RouterLink,
    SampleMark,
    WrittenAnswer,
  ],
  templateUrl: './answer-panel.html',
  styleUrl: './answer-panel.css',
  encapsulation: ViewEncapsulation.None,
  host: {
    '(document:keydown)': 'onKey($event)',
  },
})
export class AnswerPanel {
  private readonly api = inject(ApiClient);
  private readonly router = inject(Router);
  private readonly location = inject(Location);
  private readonly document = inject(DOCUMENT);
  private readonly ask = inject(Ask);
  private readonly pendingSaves = inject(PendingSaves);
  private readonly unsaved = inject(UnsavedChanges);
  private readonly surfaces = inject(Surfaces);
  private readonly live = inject(LiveAnnouncer);
  private readonly history = inject(SurfaceHistory);
  private readonly clock = inject(Clock);
  private readonly serverClock = inject(ServerClock);
  private readonly heading = viewChild<ElementRef<HTMLElement>>('heading');
  private readonly changeForm = viewChild(ChangeForm);
  private readonly destroyRef = inject(DestroyRef);

  private readonly runId = signal<string | null>(null);
  private readonly starting = signal<QuestionRequest | null>(null);
  private readonly startSave = signal<TrackedSave<Question> | null>(null);
  private readonly startFailure = signal<QuestionRequest | null>(null);
  private readonly readFailure = signal<'gone' | 'missed' | null>(null);
  private reading: Subscription | undefined;
  private watchingChange: Subscription | undefined;
  private returning = false;
  private freshRun: string | null = null;
  private addressing = false;
  protected readonly cancelling = signal(false);

  protected readonly ai = inject(AiState);
  protected readonly search = inject(ShellSearch);
  protected readonly viewport = inject(Viewport);
  protected readonly offline = inject(Connection).isOffline;
  protected readonly startUnanswered = computed(() => this.startSave()?.isWaiting() ?? false);
  protected readonly links = aiLinks;
  protected readonly result = signal<Question | null>(null);
  protected readonly reopened = computed(() => this.runId() !== this.freshRun);
  protected readonly open = computed(() => {
    return this.runId() !== null || !!this.starting() || !!this.startFailure();
  });

  protected readonly loading = computed(() => {
    const reading = this.runId() !== null && !this.result() && !this.readFailure();
    return !!this.starting() || reading;
  });
  protected readonly active = computed(() => {
    const run = this.result();
    return !!this.starting() || (!!run && pendingRun(run));
  });
  protected readonly words = computed(() => {
    const question = this.starting()?.question ?? this.result()?.question;
    return question ?? this.startFailure()?.question ?? this.search.text();
  });

  protected readonly answer = computed(() => {
    const written = this.result()?.answer;
    return written?.sources.length ? written : null;
  });

  protected readonly title = computed(() => {
    const run = this.result();

    if (this.startUnanswered()) {
      return 'Waiting for a reply';
    }

    if (this.startFailure()) {
      return 'The question didn’t start';
    }

    if (run?.print_check) {
      return printCheckTitle(run.print_check);
    }

    if (run?.answer && !this.answer()) {
      return 'I can’t answer from what Filamentry knows';
    }

    if (run?.change) {
      return 'Proposed change';
    }

    if (run) {
      return questionMessage(run);
    }

    if (this.readFailure() === 'gone') {
      return 'This answer is no longer kept';
    }

    if (this.readFailure()) {
      return 'The answer didn’t load';
    }

    return 'Making an answer';
  });

  protected readonly expired = computed(() => {
    return this.result()?.outcome === 'no_longer_kept' || this.readFailure() === 'gone';
  });

  protected readonly date = computed(() => {
    const date = this.result()?.finished_at;
    const today = new Date(this.clock.now() + this.serverClock.offsetMs()).toISOString();

    return date && localDay(date) !== localDay(today) ? formatDate(date) : null;
  });

  protected readonly showAgain = computed(() => {
    const result = this.result();

    return (
      this.ai.answers() &&
      !this.active() &&
      !!result?.question &&
      result.outcome !== 'which_one' &&
      (!result.change || (result.change.state !== 'open' && result.change.state !== 'saving'))
    );
  });

  protected readonly changeSaving = computed(() => !!this.changeForm()?.saving());
  protected readonly showChangeForm = computed(() => {
    const change = this.result()?.change;
    return !!this.changeForm() || change?.state === 'open' || change?.state === 'saving';
  });
  protected readonly changeOutcome = computed(() => {
    const state = this.result()?.change?.state;

    switch (state) {
      case 'accepted':
        return 'Accepted';
      case 'turned_down':
        return 'Turned down';
      case 'ended':
        return 'Ended';
      case 'undone':
        return 'Undone';
      default:
        return 'Not decided yet';
    }
  });
  protected readonly canChoose = computed(() => {
    const result = this.result();
    const anotherModel = result?.outcome === 'which_one' || result?.subject_from === 'last_opened';
    return this.ai.answers() && anotherModel;
  });
  protected readonly answerActions = computed(() => {
    const written = this.answer();
    const check = this.result()?.print_check;

    if (written) {
      return [written.main_link, written.other_link].flatMap((item) => {
        const link = item && answerLink(item.kind, item.id, this.result()?.subject);

        if (!item || !link) {
          return [];
        }

        return [{ link: this.router.parseUrl(link), label: answerActionLabel(item) }];
      });
    }

    if (!check) {
      const tags = aiLinks.suggestedTags;

      return this.result()?.outcome === 'suggest_tags' && tags
        ? [{ link: this.router.parseUrl(`${tags}?suggest=1`), label: 'Suggest tags' }]
        : [];
    }

    const actions = check.about
      ? [{ link: this.router.parseUrl(aiLinks.print(check.about.id)), label: 'Show the print' }]
      : [];

    if (
      check.about &&
      check.ended?.result === 'unknown' &&
      !check.ended.end_seen &&
      check.ended.owner_result === null
    ) {
      const link = answerLink('print_to_confirm', check.about.id);
      if (link) {
        actions.push({ link: this.router.parseUrl(link), label: 'Say how it went' });
      }
    }

    if (!printHasEnded(check) && check.title !== 'no_printer') {
      actions.push({ link: this.router.parseUrl(aiLinks.printer), label: 'See the live camera' });
    }

    return actions;
  });

  protected readonly needsBottomActions = computed(() => {
    const result = this.result();
    const needsChoice = result?.outcome === 'which_one' && this.canChoose();
    const canTryAgain = this.showAgain() && !this.answer() && !result?.print_check;

    return (
      this.active() ||
      this.expired() ||
      this.answerActions().length > 0 ||
      needsChoice ||
      this.retryReading() ||
      canTryAgain
    );
  });

  protected readonly retryReading = computed(() => {
    return (!!this.startFailure() && this.ai.answers()) || this.readFailure() === 'missed';
  });
  protected readonly formatDateTime = formatDateTime;

  protected updateChange(change: NonNullable<Question['change']>): void {
    this.result.update((run) => (run ? { ...run, change } : null));
  }

  protected async submitSearch(): Promise<void> {
    if (await this.close(false)) {
      this.search.submit();
    }
  }

  protected async clearSearch(): Promise<void> {
    if (await this.close(false)) {
      this.search.clear();
      this.focusSearch();
    }
  }

  constructor() {
    const interceptSearch = (event: Event) => {
      const target = event.target as Element | null;
      const field = target?.closest?.('app-header app-shell-search-field');

      if (!field || !this.open()) {
        return;
      }

      if (event instanceof KeyboardEvent && event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        void this.close();
      } else if (event instanceof KeyboardEvent && event.key === 'Enter' && !event.isComposing) {
        const input = field.querySelector('input');

        // With a marked row, Enter belongs to the field's list of choices.
        if (input && !input.getAttribute('aria-activedescendant')) {
          event.preventDefault();
          event.stopPropagation();
          void this.submitSearch();
        }
      } else if (target?.closest('button[aria-label="Clear search"]')) {
        event.preventDefault();
        event.stopPropagation();
        void this.clearSearch();
      }
    };

    this.document.addEventListener('keydown', interceptSearch, true);
    this.document.addEventListener('click', interceptSearch, true);
    this.destroyRef.onDestroy(() => {
      this.reading?.unsubscribe();
      this.watchingChange?.unsubscribe();
      this.document.removeEventListener('keydown', interceptSearch, true);
      this.document.removeEventListener('click', interceptSearch, true);
    });

    this.ask.requested
      .pipe(takeUntilDestroyed())
      .subscribe(({ request, subject }) => void this.begin(request, subject));
    this.search.cleared.pipe(takeUntilDestroyed()).subscribe(() => {
      if (this.open()) {
        void this.close(false).then((closed) => {
          if (!closed) {
            this.search.setText(this.words());
          }
        });
      }
    });

    this.router.events.pipe(takeUntilDestroyed()).subscribe((event) => {
      if (event instanceof NavigationStart) {
        this.returning = event.navigationTrigger === 'popstate';
      } else if (event instanceof NavigationEnd) {
        void this.followAddress(event.urlAfterRedirects);
      }
    });

    void this.followAddress(this.router.url);

    afterRenderEffect(() => {
      if (this.open()) {
        untracked(() => this.heading()?.nativeElement.focus({ preventScroll: true }));
      }
    });

    afterRenderEffect((onCleanup) => {
      if (this.open()) {
        this.viewport.isPhone();
        onCleanup(this.holdPage());
      }
    });
  }

  protected retry(): void {
    const failure = this.startFailure();
    const run = this.result();
    const id = this.runId();

    if (this.readFailure() && id) {
      this.follow(id);
    } else if (failure) {
      void this.begin(failure);
    } else if (run?.question) {
      const history = this.location.getState() as AnswerHistory | null;
      const subject = keptSubject(run);

      void this.begin({
        question: run.question,
        subject: subject ?? history?.subject ?? null,
        is_chosen: subject ? run.is_subject_chosen : (history?.isChosen ?? false),
      });
    }
  }

  protected pick(subject: QuestionSubject): void {
    const question = this.result()?.question;

    if (question) {
      void this.begin({ question, subject, is_chosen: true });
    }
  }

  protected chooseAnother(event: MouseEvent): void {
    if (!this.ai.answers()) {
      return;
    }

    const state = signal<PickListState<string>>({ status: 'loading' });
    const read = () => {
      state.set({ status: 'loading' });
      this.api
        .get('/api/v1/catalogue/models', { query: { recent_only: true, sort: 'recent', limit: 6 } })
        .pipe(withAnswerLimit)
        .subscribe({
          next: ({ items }) =>
            state.set({
              status: 'ready',
              options: items.map((item) => ({ value: item.id, text: item.name })),
            }),
          error: () => state.set({ status: 'failed', text: 'The models didn’t load.' }),
        });
    };
    const picker = openPickList(this.surfaces, {
      title: 'Choose another model',
      origin: event.currentTarget as HTMLElement,
      state,
      retry: read,
    });

    read();
    void picker.closed.then((choice) => {
      if (choice && 'picked' in choice) {
        this.pick({ kind: 'model', id: choice.picked });
      }
    });
  }

  protected async close(restoreFocus = true): Promise<boolean> {
    if (this.addressing || !(await this.mayClose())) {
      return false;
    }

    this.endCurrent();
    const id = this.runId();
    this.clearPanel();

    if (id) {
      const state = this.location.getState() as AnswerHistory | null;
      const target = aiLinks.answer(this.router, null);

      if (state?.answerOrigin === this.router.serializeUrl(target)) {
        await this.history.moveBy(-1);
      } else {
        await this.router.navigateByUrl(target, { replaceUrl: true });
      }
    }

    if (restoreFocus) {
      this.focusSearch();
    }

    return true;
  }

  protected async typeQuestion(): Promise<void> {
    if (await this.close(false)) {
      this.search.setText('');
      this.search.focus();
    }
  }

  protected checkQuestion(): void {
    const save = this.startSave();

    if (save?.isWaiting()) {
      void this.pendingSaves.lookUp(save);
    }
  }

  protected async cancel(): Promise<void> {
    if (this.starting()) {
      await this.close();
      return;
    }

    const id = this.runId();

    if (!id || !this.active() || this.cancelling()) {
      return;
    }

    this.cancelling.set(true);
    const cancel = this.cancelRequest(id);
    void cancel.send();
    const end = await cancel.ended;
    this.cancelling.set(false);

    if (end.kind === 'done' && end.saved && this.runId() === id) {
      this.reading?.unsubscribe();
      this.received(end.saved);
    }
  }

  protected onKey(event: KeyboardEvent): void {
    const overlay = this.document.querySelector(
      '.cdk-overlay-pane [role="dialog"], .cdk-overlay-pane app-pick-list',
    );

    if (!this.open() || overlay) {
      return;
    }

    if (event.key === 'Escape' && !event.defaultPrevented) {
      event.preventDefault();
      void this.close();
    }

    if (event.key === 'Tab' && !event.defaultPrevented) {
      this.keepFocus(event);
    }
  }

  private async begin(
    request: QuestionRequest,
    pageSubject?: Observable<QuestionSubject | null>,
  ): Promise<void> {
    if (!this.ai.answers() || this.addressing || !(await this.mayClose())) {
      return;
    }

    const current = this.runId();
    const origin = this.router.serializeUrl(aiLinks.answer(this.router, null));
    const previousEntry = this.location.getState() as AnswerHistory | null;
    const replace = current !== null;
    this.changeForm()?.end();
    this.reading?.unsubscribe();
    this.watchingChange?.unsubscribe();
    this.startFailure.set(null);
    this.readFailure.set(null);
    this.result.set(null);
    this.startSave.set(null);
    this.starting.set(request);
    this.search.setText(request.question);
    this.focusHeading();

    const subject = pageSubject ? await firstValueFrom(pageSubject) : request.subject;

    if (this.starting() !== request) {
      return;
    }

    const started = this.pendingSaves.start({
      send: (idempotencyKey) =>
        this.api.post('/api/v1/ai/questions', {
          idempotencyKey,
          body: { ...request, subject, replaces_run_id: current },
        }),
      readSaved: (stored) => {
        const id = stored?.['run_id'];

        if (typeof id !== 'string') {
          return throwError(() => new Error('The saved question has no run ID.'));
        }

        return this.api.get('/api/v1/ai/questions/{run_id}', { path: { run_id: id } });
      },
    });

    this.startSave.set(started);
    void started.send();
    const end = await started.ended;

    if (this.starting() !== request) {
      if (end.kind === 'done' && end.saved && pendingRun(end.saved)) {
        void this.cancelRequest(end.saved.run_id).send();
      }
      return;
    }

    this.startSave.set(null);

    if (end.kind !== 'done' || !end.saved) {
      this.starting.set(null);
      this.startFailure.set(request);
      this.ai.refresh();
      return;
    }

    const run = end.saved;
    this.freshRun = run.run_id;
    this.addressing = true;

    try {
      const navigated = await this.router.navigateByUrl(aiLinks.answer(this.router, run.run_id), {
        replaceUrl: replace,
        state: {
          answerOrigin: replace ? previousEntry?.answerOrigin : origin,
          subject,
          isChosen: request.is_chosen,
        } satisfies AnswerHistory,
      });

      if (navigated) {
        this.runId.set(run.run_id);
        this.received(run);
        if (pendingRun(run)) {
          this.follow(run.run_id, 1000);
        }
      } else if (pendingRun(run)) {
        void this.cancelRequest(run.run_id).send();
      }
    } finally {
      this.starting.set(null);
      this.addressing = false;
    }
  }

  private async followAddress(url: string): Promise<void> {
    const id = this.router.parseUrl(url).queryParamMap.get('answer');
    const previous = this.runId();

    if (this.addressing) {
      return;
    }

    if (id === previous) {
      if (!id && this.starting() && this.returning) {
        this.clearPanel();
      }

      return;
    }

    if (this.returning && previous) {
      if (!(await this.mayClose())) {
        await this.router.navigateByUrl(aiLinks.answer(this.router, previous), {
          state: { answerOrigin: url },
        });
        return;
      }

      this.endCurrent();
      this.focusSearch();
    } else if (!id && this.active()) {
      this.endCurrent();
    }

    this.clearPanel();
    this.runId.set(id);

    if (id) {
      this.follow(id);
    }
  }

  private follow(id: string, delay = 0): void {
    this.reading?.unsubscribe();
    this.readFailure.set(null);
    this.reading = setReading(
      () => this.api.get('/api/v1/ai/questions/{run_id}', { path: { run_id: id } }),
      delay,
      (run) => {
        if (this.runId() === id) {
          this.received(run);
        }
      },
      (error) => this.readFailure.set(error.status === 404 ? 'gone' : 'missed'),
    );
  }

  private received(run: Question): void {
    const wasPending = this.result();
    this.result.set(run);

    if (run.change?.state === 'open' || run.change?.state === 'saving') {
      this.watchChange(run.change.id);
    }

    if (run.question && (!wasPending || wasPending.run_id !== run.run_id)) {
      this.search.setText(run.question);
    } else if (run.outcome === 'no_longer_kept') {
      this.search.setText('');
    }

    if (run.outcome === 'no_answer') {
      this.ai.refresh();
    }

    const beganHere = this.starting() || (wasPending && pendingRun(wasPending));

    if (beganHere && !pendingRun(run) && run.outcome !== 'cancelled') {
      void this.live.announce('Answer ready');
    }

    if (run.filters && run.filters.filters.some(({ name }) => allowedQuestionFilter(name))) {
      void this.router.navigateByUrl(aiLinks.results(this.router, run.run_id, run.filters), {
        replaceUrl: true,
      });
    }
  }

  private watchChange(id: string): void {
    this.watchingChange?.unsubscribe();
    this.watchingChange = timer(30_000, 30_000)
      .pipe(
        exhaustMap(() => {
          if (this.document.hidden || this.offline()) {
            return of(null);
          }

          const request = this.api.get('/api/v1/ai/changes/{change_id}', {
            path: { change_id: id },
          });
          return withAnswerLimit(request).pipe(catchError(() => of(null)));
        }),
      )
      .subscribe((change) => {
        const form = this.changeForm();

        if (change && this.result()?.change?.id === id && !form?.noAnswer() && !form?.saving()) {
          this.updateChange(change);

          if (change.state !== 'open' && change.state !== 'saving') {
            this.watchingChange?.unsubscribe();
          }
        }
      });
  }

  private cancelRequest(id: string) {
    return this.pendingSaves.start({
      send: (idempotencyKey) =>
        this.api.post('/api/v1/ai/questions/{run_id}/cancel', {
          path: { run_id: id },
          idempotencyKey,
        }),
      readSaved: () => this.api.get('/api/v1/ai/questions/{run_id}', { path: { run_id: id } }),
    });
  }

  private clearPanel(): void {
    this.reading?.unsubscribe();
    this.watchingChange?.unsubscribe();
    this.runId.set(null);
    this.result.set(null);
    this.startSave.set(null);
    this.starting.set(null);
    this.startFailure.set(null);
    this.readFailure.set(null);
  }

  private endCurrent(): void {
    this.changeForm()?.end();
    const id = this.runId();
    const run = this.result();

    if (id && (!run || pendingRun(run))) {
      void this.cancelRequest(id).send();
    }
  }

  private mayClose(): Promise<boolean> {
    if (this.changeForm()?.saving()) {
      return Promise.resolve(false);
    }

    return this.changeForm()?.noAnswer() ? Promise.resolve(true) : this.unsaved.confirmLeaving();
  }

  private focusHeading(): void {
    this.heading()?.nativeElement.focus({ preventScroll: true });
  }

  private focusSearch(): void {
    setTimeout(() => {
      const search = this.document.querySelector('app-shell-search-field input');

      if (search instanceof HTMLInputElement && !search.closest('[inert]')) {
        this.search.focus();
      }
    });
  }

  private holdPage(): () => void {
    const shell = this.document.querySelector('app-shell');
    const header = shell?.querySelector('app-header');
    const strip = shell?.querySelector('app-demo-strip');
    const page = shell?.querySelector('#page-content');
    const skip = shell?.querySelector('a[href="#page-content"]');
    const phoneHeader = shell?.querySelector('app-phone-top-bar');
    const tabs = shell?.querySelector('app-bottom-tabs');

    const update = () => {
      shell?.setAttribute('data-answer-open', '');
      if (shell instanceof HTMLElement) {
        shell.style.setProperty('--answer-strip-height', `${strip?.clientHeight ?? 0}px`);
        shell.style.setProperty('--answer-header-height', `${header?.clientHeight ?? 0}px`);
      }
    };

    const headerControls = header?.querySelectorAll('a, button') ?? [];
    const blocked = [page, skip, tabs, phoneHeader, ...headerControls].filter((element) => {
      const inSearch = element?.closest('app-shell-search-field');
      return element && !inSearch && !element.hasAttribute('inert');
    });

    blocked.forEach((element) => element?.setAttribute('inert', ''));
    update();
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(update);

    if (header) {
      observer?.observe(header);
    }

    if (strip) {
      observer?.observe(strip);
    }

    return () => {
      observer?.disconnect();
      blocked.forEach((element) => element?.removeAttribute('inert'));
      shell?.removeAttribute('data-answer-open');
    };
  }

  private keepFocus(event: KeyboardEvent): void {
    const selector = [
      '.ai-answer a[href]',
      '.ai-answer button',
      '.ai-answer input',
      '.ai-answer [tabindex="0"]',
      'app-header app-shell-search-field input',
      'app-header app-shell-search-field button',
      'app-toast button',
    ].join(', ');
    const controls = Array.from(this.document.querySelectorAll<HTMLElement>(selector)).filter(
      (control) => !control.closest('[inert]') && control.getClientRects().length > 0,
    );
    const first = controls[0];
    const last = controls.at(-1);
    const focus = this.document.activeElement;

    if (event.shiftKey && focus === first && last) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && focus === last && first) {
      event.preventDefault();
      first.focus();
    }
  }
}

function setReading(
  read: () => Observable<Question>,
  delay: number,
  received: (run: Question) => void,
  failed: (error: ApiProblem) => void,
): Subscription {
  const request = () =>
    withAnswerLimit(read()).pipe(
      catchError((error: unknown) => {
        const problem = ApiProblem.from(error);
        failed(problem);
        return throwError(() => problem);
      }),
    );

  return followRun(request, delay, (error) => ApiProblem.from(error).status !== 404).subscribe({
    next: (run) => {
      if (run) {
        received(run);
      }
    },
    error: () => undefined,
  });
}
