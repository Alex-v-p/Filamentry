import {
  DestroyRef,
  InjectionToken,
  Injector,
  afterNextRender,
  computed,
  inject,
  signal,
} from '@angular/core';

import { ApiProblem } from '../../../../core/api/problem';
import type { Issue } from '../../../../core/api/quick-contracts';

export type SubmitIssue = Pick<Issue, 'message'> &
  Partial<Omit<Issue, 'message'>> & {
    /** Fallback for an existing signal-form binding without a field directive. */
    focus?: () => void;
    retry?: () => void;
  };

type Rows = Readonly<Record<string, readonly string[]>>;

export interface SubmitOptions {
  /** Signal-backed rules for a custom form. Return all applicable reasons in field order. */
  validate?: () => readonly SubmitIssue[];
  /** A controller with its own validation can publish its live reasons here. */
  issues?: () => readonly SubmitIssue[];
  submit: (overrideTokens: string[]) => void | Promise<void>;
  rows?: () => Rows;
  /** A value or revision that changes on every edit, including non-DOM picker changes. */
  revision?: () => unknown;
  unchanged?: () => boolean;
  finish?: () => void;
  noAnswer?: () => boolean;
  checkAgain?: () => void | Promise<void>;
  problem?: () => ApiProblem | null;
  review?: () => void;
}

export interface SubmitField {
  key: () => string;
  control: () => HTMLElement | null;
  typedError: () => string | null;
  reveal: () => void;
}

export const SUBMIT_HOST = new InjectionToken<{ feedback: () => SubmitFeedback | null }>(
  'SUBMIT_HOST',
);

export function fieldKey(issue: SubmitIssue, rows: Rows): string | null {
  const path = issue.field;
  if (!path) {
    return null;
  }

  const [list, index, ...rest] = path.split('.');
  if (index && /^\d+$/.test(index)) {
    const id = issue.row_id ?? rows[list]?.[Number(index)];

    // Never target a different row merely because it now has the same index.
    return id ? [list, id, ...rest].join('.') : null;
  }

  if (!issue.row_id || index === issue.row_id) {
    return path;
  }

  if (index) {
    return [list, issue.row_id, index, ...rest].join('.');
  }

  const groups = Object.keys(rows).filter((key) => rows[key].includes(issue.row_id!));
  return groups.length === 1 ? [groups[0], issue.row_id, path].join('.') : null;
}

/** One per form, created in an injection context. Never copies field values to persistent storage. */
export class SubmitFeedback {
  private readonly injector = inject(Injector);
  private readonly destroyed = inject(DestroyRef);
  private readonly fields = signal<readonly SubmitField[]>([]);
  private readonly submitted = signal(false);
  private readonly sending = signal(false);
  private readonly refused = signal<readonly SubmitIssue[]>([]);
  private readonly pass = signal(0);
  private readonly checked = computed(() => {
    this.pass();
    return this.options.validate?.() ?? [];
  });
  private snapshot: Rows = {};
  private revision: unknown;
  private lastProblem: ApiProblem | null = null;

  readonly busy = this.sending.asReadonly();
  readonly attempt = signal(0);
  readonly announcement = signal('');
  readonly notice = signal('');
  readonly waiting = computed(() => this.options.noAnswer?.() ?? false);

  readonly issues = computed<readonly SubmitIssue[]>(() => {
    const current = this.options.revision?.() === this.revision;
    const refused = this.refused().filter((issue) => issue.kind !== 'warning' || current);

    const typed = this.submitted()
      ? this.fields().flatMap((field) => {
          const message = field.typedError();

          return message ? [{ field: field.key(), message }] : [];
        })
      : [];

    return [
      ...(this.submitted() ? this.checked() : []),
      ...(this.options.issues?.() ?? []),
      ...typed,
      ...refused,
    ];
  });

  readonly warnings = computed(() => this.issues().filter((issue) => issue.kind === 'warning'));
  readonly errors = computed(() => this.issues().filter((issue) => issue.kind !== 'warning'));

  constructor(private readonly options: SubmitOptions) {}

  register(field: SubmitField): () => void {
    this.fields.update((fields) => [...fields, field]);
    return () => this.fields.update((fields) => fields.filter((item) => item !== field));
  }

  message(key: string): string | null {
    const messages = this.issues().filter((issue) => issue.field === key);

    return messages.map((issue) => issue.message).join(' ') || null;
  }

  corrected(key: string): void {
    this.refused.update((items) => items.filter((i) => i.field !== key && i.kind !== 'warning'));
    this.notice.set('');
  }

  async submit(override = false): Promise<void> {
    if (this.busy()) {
      return;
    }

    const tokens = override ? this.warnings().flatMap((i) => (i.token ? [i.token] : [])) : [];

    this.sending.set(true);
    this.notice.set('');

    try {
      if (this.waiting()) {
        await this.options.checkAgain?.();
        const problem = this.options.problem?.();
        if (problem) {
          this.refuse(problem);
        }
        return;
      }

      this.lastProblem = null;
      this.refused.set([]);
      this.pass.update((count) => count + 1);
      this.submitted.set(true);
      const rows: Rows = this.options.rows?.() ?? {};

      this.snapshot = Object.fromEntries(Object.entries(rows).map(([key, ids]) => [key, [...ids]]));
      this.revision = this.options.revision?.();

      const blocked = this.checked().some(
        (issue) => issue.kind !== 'warning' || !issue.token || !tokens.includes(issue.token),
      );
      if (blocked || (!this.options.issues && this.fields().some((field) => field.typedError()))) {
        return;
      }

      if (this.options.unchanged?.()) {
        this.notice.set('Nothing changed.');
        this.options.finish?.();
        return;
      }

      await this.options.submit(tokens);
      const problem = this.options.problem?.();
      if (problem) {
        this.refuse(problem);
      }
    } catch (error) {
      this.refuse(ApiProblem.from(error));
    } finally {
      this.sending.set(false);
      if (!this.destroyed.destroyed) {
        this.present();
      }
    }
  }

  /** For a controller that already knows whether a response is definitive. */
  refuse(problem: ApiProblem): void {
    this.lastProblem = problem;
    const action = recovery(problem, !!this.options.review);
    const issues: readonly Issue[] = problem.issues.length
      ? problem.issues
      : [{ code: problem.code, message: problem.detail, kind: 'error' }];

    this.refused.set(
      issues.map((issue) => ({
        ...issue,
        field: fieldKey(issue, this.snapshot),
        action: issue.action ?? (issue.field ? null : action),
      })),
    );
  }

  /** An ordinary refusal may also arrive through a reactive form binding. Report it just once. */
  follow(problem: ApiProblem | null): void {
    if (problem && problem !== this.lastProblem && !this.busy()) {
      this.refuse(problem);
      this.present(false);
    }
  }

  /** Called separately for late answers. They must not pull focus away from another form. */
  present(moveFocus = true): void {
    this.attempt.update((value) => value + 1);
    const issues = this.issues();
    const speech = this.waiting()
      ? 'No answer yet. Check again.'
      : this.notice() || issues.map((issue) => issue.message).join(' ');

    // Repeated identical attempts must still be announced. Editing never changes the live text.
    this.announcement.set(speech ? `Attempt ${this.attempt()}. ${speech}` : '');
    if (moveFocus && issues.length) {
      this.focus(issues);
    }
  }

  canFocus(issue: SubmitIssue): boolean {
    return !!issue.focus || this.targets(issue).length > 0;
  }

  focus(issues: readonly SubmitIssue[]): void {
    const first = issues.find((issue) => this.canFocus(issue));
    if (!first) {
      return;
    }

    this.targets(first)[0]?.reveal();
    afterNextRender(() => this.focusRendered(issues), { injector: this.injector });
  }

  private focusRendered(issues: readonly SubmitIssue[]): void {
    for (const issue of issues) {
      for (const field of this.targets(issue)) {
        const control = field.control();
        if (control) {
          control.focus({ preventScroll: true });
          control.scrollIntoView?.({ block: 'center', inline: 'nearest' });
          return;
        }
      }

      if (issue.focus) {
        issue.focus();
        return;
      }
    }
  }

  review(): void {
    this.options.review?.();
  }

  get canReview(): boolean {
    return !!this.options.review;
  }

  private targets(issue: SubmitIssue): SubmitField[] {
    return this.fields().filter((field) => field.key() === issue.field);
  }
}

function recovery(problem: ApiProblem, canReview: boolean): string {
  if (problem.status === 401) {
    return 'Sign in';
  }
  if (problem.code === 'disk_full' || problem.status === 507) {
    return 'Free up space';
  }
  if (problem.status === 409 && canReview) {
    return 'Review changes';
  }
  return 'Try again';
}
