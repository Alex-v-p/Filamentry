import { TestBed } from '@angular/core/testing';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { Connection } from '../../../core/shell/connection';
import { Surfaces, UnsavedChanges } from '../../../shared/ui/surface';
import { SuggestionRow } from './suggestion-row';
import { TagActions } from './tag-actions';
import type { SuggestedTag } from './tag-words';

const TAG: SuggestedTag = {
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

async function show(tag: SuggestedTag) {
  TestBed.configureTestingModule({
    providers: [
      { provide: Connection, useValue: { isOffline: () => false } },
      { provide: TagActions, useValue: { busy: () => false } },
      { provide: Surfaces, useValue: {} },
      { provide: UnsavedChanges, useValue: { register: () => () => undefined } },
    ],
  });
  const fixture = TestBed.createComponent(SuggestionRow);
  fixture.componentRef.setInput('tag', tag);
  const decided = vi.fn();
  fixture.componentInstance.decided.subscribe(decided);
  await fixture.whenStable();

  const view: HTMLElement = fixture.nativeElement;
  const button = (text: string) =>
    [...view.querySelectorAll('button')].find((item) => item.textContent?.trim() === text);

  return { button, decided, fixture, view };
}

describe('editing a suggested tag', () => {
  afterEach(() => TestBed.resetTestingModule());

  it('keeps the typed word on blur and commits it only when the form is submitted', async () => {
    const { button, decided, fixture, view } = await show(TAG);
    button('Change')!.click();
    await fixture.whenStable();

    const input = view.querySelector('input')!;
    input.value = 'drive bracket';
    input.dispatchEvent(new Event('input'));
    input.dispatchEvent(new FocusEvent('focusout'));
    await fixture.whenStable();

    expect(view.querySelector('input')?.value).toBe('drive bracket');
    expect(decided).not.toHaveBeenCalled();

    view.querySelector('form')!.dispatchEvent(new Event('submit', { cancelable: true }));
    expect(decided).toHaveBeenCalledWith({
      suggestion_id: TAG.id,
      decision: 'change',
      tag: 'drive bracket',
    });
  });

  it('accepts an unchanged word without sending a tag field', async () => {
    const { button, decided, fixture, view } = await show(TAG);
    button('Change')!.click();
    await fixture.whenStable();

    view.querySelector('form')!.dispatchEvent(new Event('submit', { cancelable: true }));

    expect(decided).toHaveBeenCalledWith({ suggestion_id: TAG.id, decision: 'accept' });
    expect(Object.keys(decided.mock.calls[0][0])).not.toContain('tag');
  });

  it('keeps an older suggestion readable and leaves acceptance out', async () => {
    const { button, view } = await show({ ...TAG, changed_since: 'tags' });

    expect(view.textContent).toContain('You changed the tags since');
    expect(button('Accept')).toBeUndefined();
    expect(button('Drop it')).toBeDefined();
  });
});
