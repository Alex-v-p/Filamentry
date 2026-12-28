import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { Subject } from 'rxjs';
import { afterEach, describe, expect, it } from 'vitest';

import { AiState } from '../../../core/ai/ai-state';
import { RunFollow } from '../../../core/ai/run-follow';
import type { components } from '../../../core/api/generated/api';
import { forgetKeptSaves } from '../../../core/saves/save-testing';
import {
  PAGE_URL,
  openStore,
  pageOf,
  press,
  refuse,
  settle,
  type as enterText,
} from '../testing/model-testing';
import { DescriptionSuggestions } from './description-suggestions';

const SUGGESTIONS = '/api/v1/ai/models/m1/suggestions';

type Schema = components['schemas'];

const PROPOSED: Schema['SuggestedDescription'] = {
  changed_since: null,
  id: 'description-1',
  made_at: '2026-01-15T17:00:00Z',
  model_version: null,
  parts: [
    { type: 'text', text: 'A guide with a ' },
    { type: 'value', kind: 'millimetres', value: '25' },
    { type: 'text', text: ' opening.' },
  ],
  sample: false,
  status: 'pending',
};

const RUN: Schema['RunRow'] = {
  id: 'description-run',
  asked_at: '2026-01-15T17:00:00Z',
  started_at: '2026-01-15T17:00:00Z',
  finished_at: null,
  button: 'cancel',
  button_off: null,
  done: null,
  place: null,
  sample: false,
  sort: 'description',
  status: 'running',
  stop_reason: null,
  subject: null,
  total: null,
};

async function show() {
  const follow = new Subject<Schema['RunRow']>();
  const opened = await openStore(pageOf({ description: 'Useful for cable guides.' }), undefined, [
    provideRouter([]),
    { provide: RunFollow, useValue: { details: () => follow } },
    {
      provide: AiState,
      useValue: {
        descriptions: signal(false),
        sample: signal(false),
        settings: { data: signal(undefined) },
      },
    },
  ]);
  const fixture = TestBed.createComponent(DescriptionSuggestions);
  await settle();

  return { ...opened, follow, view: fixture.nativeElement as HTMLElement };
}

describe('suggested descriptions on a model', () => {
  afterEach(() => forgetKeptSaves());

  it('keeps a pending suggestion usable when AI is off', async () => {
    const { answer, view } = await show();
    await answer(SUGGESTIONS, { tags: [], description_run: null, description: PROPOSED });

    expect(view.textContent).toContain('A guide with a 25 mm opening.');
    expect(view.textContent).toContain('Use this');
    expect(view.textContent).not.toContain('Suggest one');
  });

  it('explains a refused number without receiving or rendering the rejected text', async () => {
    const { answer, view } = await show();
    const run: Schema['RunRow'] = {
      ...RUN,
      status: 'failed',
      button: 'try_again',
      button_off: 'ai_off',
      stop_reason: 'ai_text_refused',
      finished_at: '2026-01-15T17:01:00Z',
    };
    await answer(SUGGESTIONS, { tags: [], description: null, description_run: run });

    expect(view.textContent).toContain('That suggestion isn’t shown');
    expect(view.textContent).toContain('It had a number that isn’t on this model.');
    expect(view.textContent).not.toContain('Use this');
  });
  it.each([PROPOSED, null])(
    'waits for a successful run to load its result (%j)',
    async (result) => {
      const { answer, follow, view } = await show();
      await answer(SUGGESTIONS, { tags: [], description: null, description_run: RUN });
      follow.next({ ...RUN, status: 'succeeded', finished_at: '2026-01-15T17:01:00Z' });
      await settle();

      expect(view.textContent).toContain('Loading suggested description');
      expect(view.textContent).not.toContain('No suggestion');
      expect(view.textContent).not.toContain('The AI didn’t answer.');

      await answer(SUGGESTIONS, { tags: [], description: result, description_run: null });

      expect(view.textContent).not.toContain('Loading suggested description');
      expect(view.textContent).not.toContain('The AI didn’t answer.');
      expect(view.textContent).toContain(result ? 'Use this' : 'No suggestion');
    },
  );

  it('keeps the typed description and submits it with the latest details after Use mine', async () => {
    const { answer, element, request, view } = await show();
    await answer(SUGGESTIONS, { tags: [], description_run: null, description: PROPOSED });
    await press(view, 'Edit');
    const dialog = element();
    await enterText(dialog, 'Description', 'My guide for a cable.');
    await press(dialog, 'Save description');

    const first = request('/api/v1/library/models/m1/details', 'PUT');
    expect(first.request.body.basis).toBe('basis-1');
    refuse(first, 'changed_elsewhere');
    await settle();
    await answer(
      PAGE_URL,
      pageOf({
        description: 'New text from the other device.',
        version: 2,
        basis: 'basis-2',
        tags: [
          { tag: 'owner tag', state: 'manual', origin: null, applied_by: null, proposal_id: null },
        ],
      }),
    );

    expect(dialog.textContent).toContain('My guide for a cable.');
    expect(dialog.textContent).toContain('New text from the other device.');
    await press(dialog, 'Use mine');

    const retry = request('/api/v1/library/models/m1/details', 'PUT');
    expect(retry.request.body).toMatchObject({
      basis: 'basis-2',
      description: 'My guide for a cable.',
      tags: ['owner tag'],
    });
    expect(retry.request.headers.get('Idempotency-Key')).not.toBe(
      first.request.headers.get('Idempotency-Key'),
    );
    retry.flush({ id: 'm1', event_id: null });
    await settle();
  });
});
