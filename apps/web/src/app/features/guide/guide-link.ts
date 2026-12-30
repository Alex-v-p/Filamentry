import { Component, computed, input } from '@angular/core';

/*
 * The one place that knows which sections docs/guide.md has. A button or line that leads to a
 * section that isn't written yet stays out.
 */

export const GUIDE_SECTIONS = [
  'https',
  'sign-in',
  'quick',
  'reset',
  'backup',
  'restore',
  'new-server',
  'rights',
  'printer',
  'ai',
  'timezone',
] as const;

export type GuideSection = (typeof GUIDE_SECTIONS)[number];

/** Every section that the design names; all of them are written now. */
export type PlannedGuideSection = GuideSection;

export function hasGuideSection(section: PlannedGuideSection): boolean {
  return (GUIDE_SECTIONS as readonly string[]).includes(section);
}

export function guideAddress(section: PlannedGuideSection): string {
  return `/guide#${section}`;
}

/** How it looks: in a sentence, as a button, or as the small button of a banner. */
export type GuideLinkLook = 'link' | 'button' | 'small';

const LOOK_CLASS: Record<GuideLinkLook, string> = {
  link: 'link',
  button: 'btn',
  small: 'btn sm',
};

/** A link to a section, in a new tab, so that nothing typed here is lost. */
@Component({
  selector: 'app-guide-link',
  template: `
    <a [class]="lookClass()" [href]="address()" target="_blank" rel="noopener">
      <ng-content />
    </a>
  `,
})
export class GuideLink {
  readonly section = input.required<PlannedGuideSection>();

  readonly look = input<GuideLinkLook>('link');

  protected readonly address = computed(() => guideAddress(this.section()));

  protected readonly lookClass = computed(() => LOOK_CLASS[this.look()]);
}
