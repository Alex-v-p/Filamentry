/** Every link that leads out of adding. A page that doesn't exist yet is null and left out. */
export const importLinks = {
  add: '/add',

  review: (importId: string): string => `/add/${importId}`,

  model: (modelId: string): string => `/models/${modelId}`,

  library: '/',

  allImports: '/imports' as string | null,

  saveLink: '/add/link' as string | null,

  watchFolder: '/folders/new' as string | null,
};
