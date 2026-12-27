/** Every link that leads out of adding. A page that doesn't exist yet is null and left out. */
export const importLinks = {
  add: '/add',

  review: (importId: string): string => `/add/${importId}`,

  model: (modelId: string): string => `/models/${modelId}`,

  library: '/',

  /** All imports, Save a link and Watched folders come with their own pages. */
  allImports: null as string | null,

  saveLink: null as string | null,

  watchFolder: null as string | null,
};
