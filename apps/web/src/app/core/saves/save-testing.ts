import { Provider, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { NEVER, Observable, of, throwError } from 'rxjs';

import { ApiProblem } from '../api/problem';
import { SessionStore } from '../auth/session-store';
import { SaveOutcome, SaveOutcomes } from './save-outcomes';

/* Set-up for the tests of everything that saves. */

export function apiProblem(
  code: string,
  status = 409,
  details: Partial<Pick<ApiProblem, 'fieldErrors' | 'context' | 'isAboutKey'>> = {},
): ApiProblem {
  return new ApiProblem({ kind: 'problem', status, code, detail: `Why: ${code}.`, ...details });
}

/** A refusal as the look-up stores it: the API's whole error body. */
export function problemBody(
  code: string,
  status: number,
  detail: string,
  errors: { field: string; message: string }[] = [],
): NonNullable<SaveOutcome['problem']> {
  const type = 'about:blank';

  return { type, title: code, about_key: true, context: {}, code, status, detail, errors };
}

export const NO_CONNECTION = new ApiProblem({
  kind: 'unreachable',
  status: 0,
  code: 'unreachable',
  detail: '',
});

export type LookUpAnswer = SaveOutcome | ApiProblem | 'silent';

/** What the server says about a key. It can't be reached until a test says something else. */
export class FakeLookUps {
  readonly asked: string[] = [];

  answer: LookUpAnswer = NO_CONNECTION;

  read(key: string): Observable<SaveOutcome> {
    const { answer } = this;

    this.asked.push(key);

    if (answer === 'silent') {
      return NEVER;
    }

    return answer instanceof ApiProblem ? throwError(() => answer) : of(answer);
  }
}

/**
 * Call after each test that makes forms. The spec files share one browser, and what a form keeps in it
 * would come back in the next file. A form still keeps something while it is destroyed.
 */
export function forgetKeptSaves(): void {
  TestBed.resetTestingModule();
  sessionStorage.clear();
}

export function fakeSaving() {
  const lookUps = new FakeLookUps();
  const session = signal<'signed_in' | 'signed_out'>('signed_in');
  const providers: Provider[] = [
    { provide: SaveOutcomes, useValue: lookUps },
    { provide: SessionStore, useValue: { state: session } },
  ];

  return { lookUps, session, providers };
}
