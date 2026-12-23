/** The phone tabs of the shell. They stay in view, also under a full page. */
export function phoneTabs(document: Document): HTMLElement | null {
  return document.querySelector<HTMLElement>('nav.tabs');
}

/** 0 while there are no tabs, as on a wide window or with the on-screen keyboard open. */
export function phoneTabsHeight(document: Document): number {
  return phoneTabs(document)?.getBoundingClientRect().height ?? 0;
}

/** What is in view of the demo strip: a full page starts under it. */
export function demoStripHeight(document: Document): number {
  const bottom = document.querySelector('.demo')?.getBoundingClientRect().bottom ?? 0;

  return Math.max(0, bottom);
}
