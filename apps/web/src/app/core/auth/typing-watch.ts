/** Whether anything was typed or chosen in a field since this was made. */
export interface TypingWatch {
  hasTyped(): boolean;

  stop(): void;
}

export function watchTyping(document: Document): TypingWatch {
  const events = ['input', 'change'];
  let hasTyped = false;

  const note = () => (hasTyped = true);

  // On the way down, so that a field that stops the event is noticed too.
  events.forEach((event) => document.addEventListener(event, note, true));

  return {
    hasTyped: () => hasTyped,
    stop: () => events.forEach((event) => document.removeEventListener(event, note, true)),
  };
}
