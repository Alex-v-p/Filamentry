import type { ModelSummary } from './library-types';

/**
 * Every link that leads out of a library list, in one place, and so the one place that knows which
 * pages exist. A target whose page doesn't exist yet is null: its button or menu item is then left
 * out (D1, "Left out by build for now"). Give it its address to put them back.
 */
export const libraryLinks = {
  model: (modelId: string): string => `/models/${modelId}`,

  part: (modelId: string, partId: string): string => `/models/${modelId}/parts/${partId}`,

  /** Its drawer on the model page isn't built yet (D2, "Left out by build for now"). */
  printAgain: (_modelId: string): string | null => null,

  /** For a model without a Good print; needs D2 and the planner (D5). */
  planPrint: (_modelId: string): string | null => null,

  allModels: '/',

  favourites: '/favourites',

  recent: '/recent',

  collections: '/collections',

  collection: (collectionId: string): string => `/collections/${collectionId}`,

  savedSearch: (searchId: string): string => `/searches/${searchId}`,

  tagsAndNames: '/tags',

  archive: '/archive',

  // "Add a model" ('/add'), its form for a link ('/add') and the folder picker ('/folders').
  addModel: null as string | null,

  saveLink: null as string | null,

  watchFolder: null as string | null,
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

  return { link, words: isPrinted ? 'Print again' : 'Plan a print' };
}
