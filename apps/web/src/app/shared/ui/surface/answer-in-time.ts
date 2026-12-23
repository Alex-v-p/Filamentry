/** A save without an answer counts as failed after this (docs/design/D0.md, "Forms"). */
export const ANSWER_LIMIT_MS = 15_000;

export class NoAnswer extends Error {}

/** Settles with the request, or rejects with `NoAnswer` after 15 s. */
export async function answerInTime(request: Promise<unknown>): Promise<void> {
  let timer: ReturnType<typeof setTimeout> | undefined;

  const limit = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new NoAnswer()), ANSWER_LIMIT_MS);
  });

  try {
    await Promise.race([request, limit]);
  } finally {
    clearTimeout(timer);
  }
}
