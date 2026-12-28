import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { fakeSaving, forgetKeptSaves } from '../../../core/saves/save-testing';
import { Toasts } from '../../../shared/ui/toast';
import { TagActions } from './tag-actions';
import type { DecisionResult, SuggestedTag } from './tag-words';

const DECIDE = '/api/v1/ai/tag-suggestions/decide';

const EXISTING: SuggestedTag = {
  id: 'existing',
  tag: 'wallmount',
  maker: 'ai',
  reason: [],
  changed_since: null,
  changed_to: null,
  decided_at: '2026-01-15T17:05:00Z',
  existing_tag: 'wall mount',
  is_automatic: false,
  made_at: '2026-01-15T17:00:00Z',
  sample: false,
  state: 'accepted',
};

function setup() {
  const { providers } = fakeSaving();
  const toasts = { error: vi.fn(), success: vi.fn(), worked: vi.fn() };
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(),
      provideHttpClientTesting(),
      ...providers,
      { provide: Toasts, useValue: toasts },
    ],
  });

  return {
    actions: TestBed.inject(TagActions),
    http: TestBed.inject(HttpTestingController),
    toasts,
  };
}

describe('saving tag decisions', () => {
  afterEach(() => forgetKeptSaves());

  it('sends one keyed request and uses the existing-tag message without undo', async () => {
    const { actions, http, toasts } = setup();
    actions.decide([{ suggestion_id: EXISTING.id, decision: 'accept' }]);

    const request = http.expectOne(DECIDE);
    expect(request.request.headers.has('Idempotency-Key')).toBe(true);
    request.flush({
      results: [
        {
          suggestion_id: EXISTING.id,
          suggestion: EXISTING,
          error_code: null,
          message: 'It already has “wall mount”.',
        },
      ],
    });

    await vi.waitFor(() =>
      expect(toasts.success).toHaveBeenCalledWith(
        'It already has “wall mount”.',
        expect.objectContaining({ action: undefined }),
      ),
    );
    http.verify();
  });

  it('returns successful and failed results independently from one bulk request', async () => {
    const { actions, http, toasts } = setup();
    const results: DecisionResult[] = [
      {
        suggestion_id: EXISTING.id,
        suggestion: EXISTING,
        error_code: null,
        message: 'It already has “wall mount”.',
      },
      {
        suggestion_id: 'changed',
        suggestion: null,
        error_code: 'changed_since_suggested',
        message: null,
      },
    ];
    const finished = vi.fn();

    actions.decide(
      results.map(({ suggestion_id }) => ({ suggestion_id, decision: 'accept' })),
      undefined,
      finished,
    );
    const request = http.expectOne(DECIDE);
    expect(request.request.body.decisions).toHaveLength(2);
    request.flush({ results });

    await vi.waitFor(() => expect(finished).toHaveBeenCalledWith(results));
    expect(toasts.error).toHaveBeenCalledWith(
      'This suggestion changed. Nothing was saved.',
      expect.anything(),
    );
    http.verify();
  });
});
