import { Injectable, inject } from '@angular/core';
import { Router } from '@angular/router';
import { Observable, Subject, catchError, map, of } from 'rxjs';

import { ApiClient } from '../api/api-client';
import type { components } from '../api/generated/api';
import { withAnswerLimit } from '../saves/answer-limit';
import { aiLinks } from './ai-links';
import { AiState } from './ai-state';

export type Question = components['schemas']['AskedQuestion'];
export type QuestionRequest = components['schemas']['QuestionRequest'];
export type QuestionSubject = components['schemas']['QuestionSubject'];

/** Called by an explicit Ask row, example or button. No subscription to search submissions. */
@Injectable({ providedIn: 'root' })
export class Ask {
  private readonly ai = inject(AiState);
  private readonly api = inject(ApiClient);
  private readonly router = inject(Router);
  private readonly requests = new Subject<{
    request: QuestionRequest;
    subject: Observable<QuestionSubject | null>;
  }>();

  readonly requested = this.requests.asObservable();

  open(words: string, subject?: QuestionSubject | null): void {
    const question = words.trim();

    if (this.ai.answers() && question && [...question].length <= 200) {
      this.requests.next({
        request: { question, is_chosen: false },
        subject: subject === undefined ? this.pageSubject() : of(subject),
      });
    }
  }

  /** A kept answer may be opened even with AI off. */
  show(runId: string): void {
    void this.router.navigateByUrl(aiLinks.answer(this.router, runId));
  }

  private pageSubject(): Observable<QuestionSubject | null> {
    const path = this.router.parseUrl(this.router.url).root.children['primary']?.segments;
    const [page, item, subitem] = path?.map((segment) => segment.path) ?? [];

    if (page === 'models' && item) {
      return of({ kind: 'model', id: item });
    }

    if (page === 'printer' && item === 'prints' && subitem) {
      return of({ kind: 'print', id: subitem });
    }

    if (page === 'planner') {
      return withAnswerLimit(this.api.get('/api/v1/planner/page')).pipe(
        map(({ plan }) => (plan ? { kind: 'plan' as const, id: plan.plan_id } : null)),
        catchError(() => of(null)),
      );
    }

    return of(null);
  }
}
