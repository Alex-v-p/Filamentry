/**
 * The parts that arrive one by one. While one is false, its menu entry, links and texts are left
 * out and the app says it isn't part of this version. Set it to true when its page is joined, and
 * take its name out of "Not in this version" in the README; nothing else is needed.
 *
 * Links between the pages of Alerts, the camera trial included, are in `alert-links.ts`.
 */
export const BUILT_PAGES: Record<
  'ai' | 'aiRuns' | 'aiSettings' | 'suggestedTags' | 'searchByMeaning' | 'cameraDetection',
  boolean
> = {
  /** /ai: asking questions, with its menu entry. */
  ai: false,

  /** /ai/runs/<id>: one answer, from Activity. */
  aiRuns: false,

  /** /ai/settings. */
  aiSettings: false,

  /** Asking AI for tags, and accepting them without a question. */
  suggestedTags: false,

  /** The choice "by meaning" in the library's search. */
  searchByMeaning: false,

  /** /alerts/detection: setting up the camera checks. */
  cameraDetection: false,
};
