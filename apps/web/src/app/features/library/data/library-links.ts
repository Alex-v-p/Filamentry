import { BUILT_PAGES } from '../../../core/shell/built-pages';

import type { ModelSummary } from './library-types';

/**
 * Every link that leads out of a library list, in one place, and so the one place that knows which
 * pages exist. A target whose page doesn't exist yet is null: its button or menu item is then left
 * out (D1, "Left out by build for now"). Give it its address to put them back.
 */
export const libraryLinks = {
  model: (modelId: string): string => `/models/${modelId}`,

  /** The drawer on the model page (D2). */
  printAgain: (modelId: string): string | null => `/models/${modelId}/print`,

  /** For a model without a Good print: the same drawer. */
  planPrint: (modelId: string): string | null => `/models/${modelId}/print`,

  allModels: '/',

  favourites: '/favourites',

  recent: '/recent',

  collections: '/collections',

  collection: (collectionId: string): string => `/collections/${collectionId}`,

  savedSearch: (searchId: string): string => `/searches/${searchId}`,

  tagsAndNames: '/tags',

  get suggestedTags(): string | null {
    return BUILT_PAGES.suggestedTags ? '/library/suggested-tags' : null;
  },

  archive: '/archive',

  addModel: '/add' as string | null,

  saveLink: '/add/link' as string | null,

  watchFolder: '/folders/new' as string | null,
};

/**
 * The one way to print a model: "Print again" once it was printed, else "Plan a print". Null
 * without its page, and for a model with several needed parts (D10).
 */
export function printOffer(model: ModelSummary): { link: string; words: string } | null {
  const isPrinted = model.print_count > 0;
  const link = isPrinted ? libraryLinks.printAgain(model.id) : libraryLinks.planPrint(model.id);

  if (!link || model.standing.needed_parts > 1) {
    return null;
  }

  return {
    // Without a file there is nothing to work out; its page says how to add one (G43.5).
    link: model.standing.has_file ? link : libraryLinks.model(model.id),
    words: isPrinted ? 'Print again' : 'Plan a print',
  };
}
