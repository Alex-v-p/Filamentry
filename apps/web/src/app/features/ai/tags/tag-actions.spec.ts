import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { PendingSaves } from '../../../core/saves/pending-saves';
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
  const { providers, lookUps } = fakeSaving();
  const toasts = {
    error: vi.fn(),
    success: vi.fn(),
    worked: vi.fn(),
    noAnswer: vi.fn(() => 1),
  };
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
    lookUps,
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
  it('puts back the tags from the new undo event, even when some selected tags were skipped', async () => {
    const { actions, http, toasts } = setup();
    actions.automatic('undo', ['already-undone', 'removed-now'], document.body);
    http.expectOne('/api/v1/ai/automatic-tags/undo').flush({
      changed: 1,
      event_id: 'this-undo',
      event_ids: ['this-undo'],
    });

    await vi.waitFor(() => expect(toasts.success).toHaveBeenCalled());
    const [text, options] = toasts.success.mock.calls[0];
    expect(text).toBe('AI tags removed');
    expect(options.action.label).toBe('Put back');
    options.action.run();

    const putBack = http.expectOne('/api/v1/activity/this-undo/undo');
    expect(putBack.request.headers.has('Idempotency-Key')).toBe(true);
    expect(putBack.request.body).toBeNull();
    http.expectNone('/api/v1/ai/automatic-tags/put-back');
    putBack.flush({ event_id: 'put-back', changes: {} });
    await vi.waitFor(() => expect(toasts.success).toHaveBeenCalledTimes(2));
    http.verify();
  });

  it.each(['accept', 'reject'] as const)(
    'looks up a lost %s answer without sending it twice',
    async (decision) => {
      const { actions, http, lookUps, toasts } = setup();
      const submitted = [{ suggestion_id: 'one-suggestion', decision }];
      const finished = vi.fn();

      actions.decide(submitted, undefined, finished);
      const sent = http.expectOne(DECIDE);
      const key = sent.request.headers.get('Idempotency-Key');
      expect(key).not.toBeNull();
      sent.error(new ProgressEvent('error'));
      await vi.waitFor(() => expect(toasts.noAnswer).toHaveBeenCalled());

      actions.decide(submitted);
      http.expectNone(DECIDE);
      lookUps.answer = {
        state: 'done',
        result: {
          results: [
            { suggestion_id: 'one-suggestion', error_code: null, message: null, suggestion: null },
          ],
        },
      };

      await TestBed.inject(PendingSaves).lookUpNow();
      await vi.waitFor(() => expect(finished).toHaveBeenCalledTimes(1));
      expect(lookUps.asked).toContain(key);
      http.verify();
    },
  );
});
