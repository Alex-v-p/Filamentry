import { describe, expect, it } from 'vitest';

import {
  DecisionResult,
  ModelSuggestions,
  SuggestedTag,
  canUndo,
  decisionError,
  decisionText,
  holdNewSuggestions,
  tagError,
} from './tag-words';

function suggestionOf(overrides: Partial<SuggestedTag> = {}): SuggestedTag {
  return {
    id: 'tag-1',
    tag: 'wallmount',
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
    ...overrides,
  };
}

describe('tag decisions', () => {
  it('uses the server message and leaves nothing to undo when the tag was already there', () => {
    const result: DecisionResult = {
      suggestion_id: 'tag-1',
      error_code: null,
      message: 'It already has “wall mount”.',
      suggestion: suggestionOf({ state: 'accepted', existing_tag: 'wall mount' }),
    };

    expect(decisionText(result, { decision: 'accept', suggestion_id: 'tag-1' })).toBe(
      result.message,
    );
    expect(canUndo(result, 'accept')).toBe(false);
  });

  it('offers Undo for a change that wrote an own tag', () => {
    const result: DecisionResult = {
      suggestion_id: 'tag-1',
      error_code: null,
      message: null,
      suggestion: suggestionOf({ state: 'changed', changed_to: 'drive bracket' }),
    };

    expect(canUndo(result, 'change')).toBe(true);
    expect(decisionText(result, { decision: 'change', suggestion_id: 'tag-1' })).toBe(
      'You accepted “drive bracket”',
    );
  });

  it('distinguishes a decision made in another tab from a changed suggestion', () => {
    expect(decisionError('already_rejected')).toBe('Already rejected on another device');
    expect(decisionError('suggestion_changed')).toBe('This suggestion changed. Nothing was saved.');
  });

  it('validates words by character count after trimming', () => {
    expect(tagError('   ')).toBe('Enter a tag.');
    expect(tagError('🚀'.repeat(40))).toBeNull();
    expect(tagError('a'.repeat(41))).toBe('Enter up to 40 characters.');
  });
});

describe('new suggestions', () => {
  it('holds new rows and replacements while preserving the server order of known rows', () => {
    const a = suggestionOf({ id: 'a', tag: 'bracket' });
    const b = suggestionOf({ id: 'b', tag: 'small', maker: 'rule' });
    const newTag = suggestionOf({ id: 'c', tag: 'cable management' });
    const model: ModelSuggestions = {
      model_id: 'model-1',
      model_name: 'Sleeve',
      is_demo: false,
      own_tags: [],
      own_tags_only: false,
      suggestions: [newTag, a, b],
    };

    const shown = holdNewSuggestions([model], new Set(['a', 'b']));
    expect(shown[0].suggestions).toEqual([a, b]);
    expect(model.suggestions).toEqual([newTag, a, b]);
  });
});
