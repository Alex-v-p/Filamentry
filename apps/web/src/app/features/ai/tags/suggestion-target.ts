import type { ModelSuggestions, SuggestedTag } from './tag-words';

export interface SuggestionTarget {
  model: ModelSuggestions;
  tag: SuggestedTag;
}
