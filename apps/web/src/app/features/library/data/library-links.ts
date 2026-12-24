/**
 * Every link that leads out of a library list, in one place. A target whose page doesn't exist
 * yet is null: the button is then left out.
 */
export const libraryLinks = {
  model: (modelId: string): string => `/models/${modelId}`,

  part: (modelId: string, partId: string): string => `/models/${modelId}/parts/${partId}`,

  // ASSUMPTION(print-again): the page comes with the model page (D2), so there is no button yet.
  printAgain: (_modelId: string): string | null => null,

  allModels: '/',

  favourites: '/favourites',

  recent: '/recent',

  collections: '/collections',

  collection: (collectionId: string): string => `/collections/${collectionId}`,

  savedSearch: (searchId: string): string => `/searches/${searchId}`,

  tagsAndNames: '/tags',

  archive: '/archive',

  addModel: '/add',

  saveLink: '/add',

  watchFolder: '/folders',
};
