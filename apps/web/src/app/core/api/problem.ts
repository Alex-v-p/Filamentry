import { HttpErrorResponse } from '@angular/common/http';

import type { components } from './generated/api';
import type { Issue } from './quick-contracts';

type ProblemBody = components['schemas']['Problem'];

/**
 * - `problem`: the API answered and said why it refused.
 * - `offline`: this device has no network.
 * - `unreachable`: the server or proxy did not answer.
 * - `unexpected`: something answered, but not in the API's error format.
 */
export type ApiProblemKind = 'problem' | 'offline' | 'unreachable' | 'unexpected';

export interface FieldProblem {
  field: string;
  message: string;
}

export interface ApiProblemDetails {
  kind: ApiProblemKind;
  status: number;
  code: string;
  detail: string;
  fieldErrors?: readonly FieldProblem[];
  context?: Readonly<Record<string, unknown>>;
  correlationId?: string | null;
  isAboutKey?: boolean;
}

const UNREACHABLE_DETAIL = 'The app cannot reach its server. Check the connection and try again.';
const OFFLINE_DETAIL = 'This device is offline.';
const UNEXPECTED_DETAIL = 'Something went wrong. Try again.';

export class ApiProblem extends Error {
  readonly kind: ApiProblemKind;

  readonly status: number;

  readonly code: string;

  readonly detail: string;

  readonly issues: readonly Issue[];

  readonly fieldErrors: readonly FieldProblem[];

  readonly context: Readonly<Record<string, unknown>>;

  readonly correlationId: string | null;

  /**
   * The server looked the request's `Idempotency-Key` up and this is its answer. False for every
   * error that came before that, or that doesn't say so.
   */
  readonly isAboutKey: boolean;

  constructor(details: ApiProblemDetails) {
    super(details.detail);

    this.name = 'ApiProblem';
    this.kind = details.kind;
    this.status = details.status;
    this.code = details.code;
    this.detail = details.detail;
    this.context = details.context ?? {};
    const raw = this.context['issues'];
    const issues: Issue[] = Array.isArray(raw) ? raw.filter(isIssue) : [];
    const errors = (details.fieldErrors ?? []).filter(
      (error) => typeof error?.field === 'string' && typeof error.message === 'string',
    );

    for (const { field, message, kind } of issues) {
      const known = errors.some((error) => error.field === field && error.message === message);
      if (field && kind === 'error' && !known) {
        errors.push({ field, message });
      }
    }

    for (const { field, message } of errors) {
      if (!issues.some((e) => e.field === field && e.message === message)) {
        issues.push({ kind: 'error', code: details.code, field, message });
      }
    }

    this.issues = issues;
    this.fieldErrors = errors;
    this.correlationId = details.correlationId ?? null;
    this.isAboutKey = details.isAboutKey ?? false;
  }

  /** The request never got an answer, so it is not known whether a change was made. */
  get isConnectionProblem(): boolean {
    return this.kind === 'offline' || this.kind === 'unreachable';
  }

  fieldError(field: string): string | null {
    return this.fieldErrors.find((error) => error.field === field)?.message ?? null;
  }

  /** A problem that the API sent inside another answer; null when it isn't in the API's format. */
  static fromBody(body: unknown): ApiProblem | null {
    const problem = readBody(body);
    const status = problem?.['status'];

    return problem ? fromProblemBody(problem, typeof status === 'number' ? status : 0) : null;
  }

  static from(error: unknown): ApiProblem {
    if (error instanceof ApiProblem) {
      return error;
    }

    if (error instanceof HttpErrorResponse) {
      return fromHttpError(error);
    }

    // For example a timeout of a poll.
    if ((error as { name?: unknown } | null)?.name === 'TimeoutError') {
      return connectionProblem(0);
    }

    return new ApiProblem({
      kind: 'unexpected',
      status: 0,
      code: 'unexpected_error',
      detail: UNEXPECTED_DETAIL,
    });
  }
}

function connectionProblem(status: number): ApiProblem {
  const isOffline = globalThis.navigator?.onLine === false;

  return new ApiProblem({
    kind: isOffline ? 'offline' : 'unreachable',
    status,
    code: isOffline ? 'offline' : 'unreachable',
    detail: isOffline ? OFFLINE_DETAIL : UNREACHABLE_DETAIL,
  });
}

function fromHttpError(error: HttpErrorResponse): ApiProblem {
  if (error.status === 0) {
    return connectionProblem(0);
  }

  const body = readBody(error.error);
  const correlationId = error.headers.get('X-Correlation-Id');
  const problem = body && fromProblemBody(body, error.status, correlationId);

  if (problem) {
    return problem;
  }

  // A proxy that cannot reach the API answers with its own page.
  if ([502, 503, 504].includes(error.status)) {
    return connectionProblem(error.status);
  }

  return new ApiProblem({
    kind: 'unexpected',
    status: error.status,
    code: 'unexpected_response',
    detail: UNEXPECTED_DETAIL,
    correlationId,
  });
}

/** Reads the API's own error format; null when there is no `code` in it. */
function fromProblemBody(
  body: Record<string, unknown>,
  status: number,
  correlationId: string | null = null,
): ApiProblem | null {
  if (typeof body['code'] !== 'string') {
    return null;
  }

  return new ApiProblem({
    kind: 'problem',
    status,
    code: body['code'],
    detail: typeof body['detail'] === 'string' ? body['detail'] : UNEXPECTED_DETAIL,
    fieldErrors: Array.isArray(body['errors']) ? (body['errors'] as FieldProblem[]) : [],
    context: (body['context'] as Record<string, unknown> | undefined) ?? {},
    correlationId: (body['correlation_id'] as string | null | undefined) ?? correlationId,
    isAboutKey: readAboutKey(body),
  });
}

/** The only place that knows the name of this field. Without it an error proves nothing. */
function readAboutKey(body: Record<string, unknown>): boolean {
  return (body as Partial<ProblemBody>).about_key === true;
}

/** Error bodies arrive parsed, as text, or as bytes when the request asked for a file. */
function readBody(body: unknown): Record<string, unknown> | null {
  try {
    if (body instanceof ArrayBuffer) {
      return readBody(new TextDecoder().decode(body));
    }

    const parsed: unknown = typeof body === 'string' ? JSON.parse(body) : body;

    return typeof parsed === 'object' && parsed !== null
      ? (parsed as Record<string, unknown>)
      : null;
  } catch {
    return null;
  }
}

function isIssue(value: unknown): value is Issue {
  const issue = value as Partial<Issue> | null;

  return (
    typeof issue?.code === 'string' &&
    typeof issue.message === 'string' &&
    (issue.kind === 'error' || issue.kind === 'warning') &&
    [issue.field, issue.row_id, issue.token, issue.action].every(
      (part) => part == null || typeof part === 'string',
    )
  );
}
