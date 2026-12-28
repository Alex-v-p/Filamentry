import { BreakpointObserver } from '@angular/cdk/layout';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of } from 'rxjs';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { AiState } from '../../../core/ai/ai-state';
import { fakeSaving, forgetKeptSaves } from '../../../core/saves/save-testing';
import { FakeSurfaces } from '../../../shared/ui/forms/fake-surfaces';
import { PhoneForm, Surfaces } from '../../../shared/ui/surface';
import { button, settle } from '../../models/testing/model-testing';
import { SuggestedTagsPage } from './suggested-tags-page';
import { TagActions } from './tag-actions';
import type { DecisionResult, SuggestedTag, TagDecision } from './tag-words';

const BRACKET: SuggestedTag = {
  id: 'bracket',
  tag: 'bracket',
  maker: 'ai',
  reason: [],
  changed_since: null,
  changed_to: null,
  decided_at: null,
  existing_tag: null,
  is_automatic: false,
  made_at: '2026-01-15T17:00:00Z',
  sample: false,
  state: 'open',
};
const MOUNT = { ...BRACKET, id: 'mount', tag: 'mount' };

describe('changing several suggested tags', () => {
  afterEach(() => forgetKeptSaves());

  it('submits unchanged words as accepts and reopens only the failed word with its draft', async () => {
    const { providers } = fakeSaving();
    const decide =
      vi.fn<
        (
          decisions: TagDecision[],
          about: HTMLElement,
          finished: (answer: DecisionResult[]) => void,
        ) => void
      >();
    TestBed.configureTestingModule({
      providers: [
        ...providers,
        provideRouter([]),
        provideHttpClient(),
        provideHttpClientTesting(),
        {
          provide: AiState,
          useValue: { tags: signal(false), settings: { data: signal(undefined) } },
        },
        { provide: BreakpointObserver, useValue: { observe: () => of({ matches: false }) } },
        { provide: PhoneForm, useValue: { isPhone: signal(false) } },
        { provide: Surfaces, useExisting: FakeSurfaces },
        {
          provide: TagActions,
          useValue: { changed: signal(0), reopened: signal([]), busy: () => false, decide },
        },
      ],
    });
    const fixture = TestBed.createComponent(SuggestedTagsPage);
    const http = TestBed.inject(HttpTestingController);
    const surfaces = TestBed.inject(FakeSurfaces);
    const view: HTMLElement = fixture.nativeElement;
    await settle();
    http
      .expectOne((request) => request.url === '/api/v1/ai/tag-suggestions')
      .flush({
        items: [
          {
            model_id: 'm1',
            model_name: 'Sleeve',
            is_demo: false,
            own_tags: [],
            own_tags_only: false,
            suggestions: [BRACKET, MOUNT],
          },
        ],
        counts: { review: 2, ai: 2, rules: 0, rejected: 0, added: 0 },
        never_looked_at: 0,
        offset: 0,
        limit: 20,
        total: 1,
        run: null,
      });
    await settle();

    button(view, 'Select all').click();
    await settle();
    button(view, 'Change tags').click();
    await settle();
    const dialog = surfaces.current!.element;
    const mount = dialog.querySelectorAll<HTMLInputElement>('input.field')[1];
    mount.value = 'wall mount';
    mount.dispatchEvent(new Event('input'));
    dialog.querySelector('form')!.dispatchEvent(new Event('submit', { cancelable: true }));
    await settle();

    const [decisions, , finished] = decide.mock.calls[0];
    expect(decisions).toEqual([
      { suggestion_id: BRACKET.id, decision: 'accept' },
      { suggestion_id: MOUNT.id, decision: 'change', tag: 'wall mount' },
    ]);
    finished([
      {
        suggestion_id: BRACKET.id,
        suggestion: { ...BRACKET, state: 'accepted' },
        error_code: null,
        message: null,
      },
      { suggestion_id: MOUNT.id, suggestion: null, error_code: 'validation_error', message: null },
    ]);
    await settle();

    button(view, 'Change tags').click();
    await settle();
    const retry = surfaces.current!.element;
    const words = [...retry.querySelectorAll<HTMLInputElement>('input.field')];
    expect(words.map((field) => field.value)).toEqual(['wall mount']);
    surfaces.current!.ref.close();
    http.verify();
  });
});
