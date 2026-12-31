/** Every address of a model (docs/design/D2.md, "Routes"). */
export const modelLinks = {
  model: (modelId: string): string => `/models/${modelId}`,

  edit: (modelId: string): string => `/models/${modelId}/edit`,

  addRevision: (modelId: string): string => `/models/${modelId}/revisions/new`,

  fit: (modelId: string, revisionId: string): string =>
    `/models/${modelId}/revisions/${revisionId}/fit`,

  addFiles: (modelId: string): string => `/models/${modelId}/files/new`,

  compare: (modelId: string): string => `/models/${modelId}/compare`,

  prints: (modelId: string): string => `/models/${modelId}/prints`,

  print: (modelId: string, printId: string): string => `/models/${modelId}/prints/${printId}`,

  printEdit: (modelId: string, printId: string): string =>
    `/models/${modelId}/prints/${printId}/edit`,

  printAgain: (modelId: string): string => `/models/${modelId}/print`,

  /** With `?plan=1` the model page opens "What to build" (Q21): a model with several parts. */
  planParts: (modelId: string): [string[], { queryParams: { plan: string } }] => [
    ['/models', modelId],
    { queryParams: { plan: '1' } },
  ],
};
