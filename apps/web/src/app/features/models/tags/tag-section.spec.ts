import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { afterEach, describe, expect, it } from 'vitest';

import { AiState } from '../../../core/ai/ai-state';
import type { components } from '../../../core/api/generated/api';
import { forgetKeptSaves } from '../../../core/saves/save-testing';
import type { TagView } from '../data/model-types';
import { openStore, pageOf, settle } from '../testing/model-testing';
import { TagSection } from './tag-section';

const SUGGESTIONS = '/api/v1/ai/models/m1/suggestions';
const AUTOMATIC_UNDO = '/api/v1/ai/automatic-tags/undo';
const TAG: TagView = {
  tag: 'wall mount',
  state: 'accepted',
  origin: 'ai',
  applied_by: 'automatic',
  proposal_id: 'library-proposal',
};

const SUGGESTION: components['schemas']['TagSuggestionOut'] = {
  id: 'ai-suggestion',
  tag: TAG.tag,
  maker: 'ai',
  reason: [],
  changed_since: null,
  changed_to: null,
  decided_at: '2026-01-15T17:05:00Z',
  existing_tag: null,
  is_automatic: true,
  made_at: '2026-01-15T17:00:00Z',
  sample: false,
  state: 'accepted',
};

describe('undoing an automatic tag on a model', () => {
  afterEach(() => forgetKeptSaves());

  it('requires a current accepted automatic suggestion and sends only its ID', async () => {
    const { answer, http, readAgain, request } = await openStore(
      pageOf({ tags: [TAG] }),
      undefined,
      [
        provideRouter([]),
        { provide: AiState, useValue: { tags: () => false, sample: () => false } },
      ],
    );
    const fixture = TestBed.createComponent(TagSection);
    await settle();
    const view: HTMLElement = fixture.nativeElement;
    const undo = () =>
      [...view.querySelectorAll('button')].find((item) => item.textContent?.trim() === 'Undo')!;

    expect(view.textContent).toContain('Added by AI');
    expect(undo().getAttribute('aria-disabled')).toBe('true');
    undo().click();
    http.expectNone((item) => item.method === 'POST');

    await answer(SUGGESTIONS, {
      tags: [],
      description: null,
      description_run: null,
    });
    expect(undo().getAttribute('aria-disabled')).toBe('true');
    undo().click();
    http.expectNone((item) => item.method === 'POST');

    await readAgain(pageOf({ tags: [TAG], version: 2 }));
    await answer(SUGGESTIONS, { tags: [SUGGESTION], description: null, description_run: null });
    expect(undo().getAttribute('aria-disabled')).not.toBe('true');
    undo().click();

    const sent = request(AUTOMATIC_UNDO, 'POST');
    expect(sent.request.body).toEqual({ suggestion_ids: [SUGGESTION.id] });
    expect(sent.request.headers.has('Idempotency-Key')).toBe(true);
    http.expectNone('/api/v1/library/models/m1/tags/remove');
    sent.flush({ changed: 0, event_id: null, event_ids: [] });
    await settle();
  });
});
