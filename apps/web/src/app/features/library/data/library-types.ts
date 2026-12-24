/** The shapes of the library's answers, named once for the whole feature. */
import type { components } from '../../../core/api/generated/api';

type Schemas = components['schemas'];

export type ModelSummary = Schemas['ModelSummary'];

export type ModelStanding = Schemas['ModelStanding'];

export type ModelFacts = Schemas['ModelFacts'];

export type CatalogueList = Schemas['CatalogueList'];

export type CatalogueContents = Schemas['CatalogueContents'];

export type CollectionInfo = Schemas['CollectionInfo'];

export type SavedSearch = Schemas['SavedSearchOut'];

export type SavedFilters = Schemas['SavedFilters-Output'];

export type SearchOutcome = Schemas['SearchOutcome'];

export type TextRange = Schemas['TextRange'];

export type SortOrder = Schemas['SavedSort'];

/** "24 at a time" (D1, "Many models"). */
export const MODELS_AT_ONCE = 24;

/** The list the page shows; the filters narrow it further. */
export type LibraryPlace =
  | { kind: 'all' }
  | { kind: 'favourites' }
  | { kind: 'recent' }
  | { kind: 'collection'; id: string }
  | { kind: 'search'; id: string };
