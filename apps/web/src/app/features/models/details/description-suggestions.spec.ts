import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { afterEach, describe, expect, it } from 'vitest';

import { AiState } from '../../../core/ai/ai-state';
import type { components } from '../../../core/api/generated/api';
import { forgetKeptSaves } from '../../../core/saves/save-testing';
import { openStore, pageOf, settle } from '../testing/model-testing';
import { DescriptionSuggestions } from './description-suggestions';

const SUGGESTIONS = '/api/v1/ai/models/m1/suggestions';

async function show() {
  const opened = await openStore(pageOf({ description: 'Useful for cable guides.' }), undefined, [
    provideRouter([]),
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

  return { ...opened, view: fixture.nativeElement as HTMLElement };
}

describe('suggested descriptions on a model', () => {
  afterEach(() => forgetKeptSaves());

  it('keeps a pending suggestion usable when AI is off', async () => {
    const { answer, view } = await show();
    const result: components['schemas']['SuggestionsOfModel'] = {
      tags: [],
      description_run: null,
      description: {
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
      },
    };
    await answer(SUGGESTIONS, result);

    expect(view.textContent).toContain('A guide with a 25 mm opening.');
    expect(view.textContent).toContain('Use this');
    expect(view.textContent).not.toContain('Suggest one');
  });

  it('explains a refused number without receiving or rendering the rejected text', async () => {
    const { answer, view } = await show();
    const run: components['schemas']['RunRow'] = {
      id: 'description-run',
      asked_at: '2026-01-15T17:00:00Z',
      started_at: null,
      finished_at: '2026-01-15T17:01:00Z',
      button: 'try_again',
      button_off: 'ai_off',
      done: null,
      place: null,
      sample: false,
      sort: 'description',
      status: 'failed',
      stop_reason: 'ai_text_refused',
      subject: null,
      total: null,
    };
    await answer(SUGGESTIONS, { tags: [], description: null, description_run: run });

    expect(view.textContent).toContain('That suggestion isn’t shown');
    expect(view.textContent).toContain('It had a number that isn’t on this model.');
    expect(view.textContent).not.toContain('Use this');
  });
});
