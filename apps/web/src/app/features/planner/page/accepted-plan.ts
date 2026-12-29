/** The accepted plan on one page (boards A17, A20, K55 to K58). Order and words come from data. */
import { Component, computed, inject, input, output } from '@angular/core';
import { RouterLink } from '@angular/router';

import { OFFLINE_REASON_ID } from '../../../core/shell/connection';
import { Viewport } from '../../../core/shell/viewport';
import { Button } from '../../../shared/ui/button/button';
import { FilamentDot } from '../../../shared/ui/filament';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { Icon } from '../../../shared/ui/icon/icon';
import { printerLinks } from '../../printer/printer-links';
import { plannerLinks } from '../data/planner-links';
import type { PlanPageData } from '../data/plan-page-store';
import {
  plateLabel,
  swapHours,
  timelineBars,
  visitLines,
  waitsForNewSlice,
} from '../data/timeline-data';
import type { PanelCommand } from '../panels/panel-buttons';
import { PlanPanel } from '../panels/plan-panel';
import { PlateMenus } from '../menus/plate-menus';
import { plateRow } from '../plates/plate-row';
import { PlateTable, type PlateMenuAsked } from '../plates/plate-table';
import { headlineWords } from '../text/headline-text';
import {
  acceptedText,
  endText,
  leftOutTitle,
  rules,
  splitParts,
  spoolLines,
} from '../text/page-text';
import { timeText } from '../text/tentative';
import { timelineDescription } from '../text/timeline-text';
import { whenText } from '../text/when-text';
import { DayTimeline } from '../timeline/day-timeline';
import { VisitList } from '../visits/visit-list';

@Component({
  selector: 'app-accepted-plan',
  imports: [
    Button,
    DayTimeline,
    DemoMark,
    FilamentDot,
    Icon,
    PlanPanel,
    PlateTable,
    RouterLink,
    VisitList,
  ],
  templateUrl: './accepted-plan.html',
  styleUrl: './accepted-plan.css',
  host: { class: 'col g32' },
})
export class AcceptedPlan {
  readonly data = input.required<PlanPageData>();

  readonly offline = input(false);

  readonly commanded = output<PanelCommand>();

  readonly changeAsked = output<HTMLElement>();

  protected readonly viewport = inject(Viewport);

  private readonly plateMenus = inject(PlateMenus);

  protected readonly links = plannerLinks;

  protected readonly offlineReason = OFFLINE_REASON_ID;

  protected readonly page = computed(() => this.data().page);

  protected readonly rows = computed(() => this.data().rows);

  protected readonly tableRows = computed(() => {
    const running = this.page().running;

    return this.rows().map((row) => {
      const shown = plateRow(row);

      if (shown.status.code === 'printing') {
        const name = running && running.attempt_id === row.attempt_id ? running.name : null;

        return { ...shown, status: { ...shown.status, name: name ?? row.plate.name } };
      }

      return shown;
    });
  });

  protected readonly bars = computed(() => timelineBars(this.rows()));

  protected readonly hours = computed(() => swapHours(this.page().days));

  protected readonly description = computed(() => timelineDescription(this.bars()));

  /** A print outside the plan that still has to come off the bed. */
  private readonly outsidePrint = computed(() => {
    const running = this.page().running;

    return running && !running.plate ? running.name : null;
  });

  protected readonly visits = computed(() => visitLines(this.page().visits, this.outsidePrint()));

  protected readonly subline = computed(() =>
    acceptedText(this.page().plan?.accepted_at, this.page().now),
  );

  protected readonly headline = computed(() => {
    const { headline, running } = this.page();

    if (!headline) {
      return null;
    }

    if (running && ['take_it_off', 'start_now', 'check_bed'].includes(headline.code)) {
      return { title: 'Wait for the current print to end', sentences: [] };
    }

    const next = this.rows().find((row) => row.plate.run_id === headline.starts?.run_id);

    return headlineWords(headline, this.outsidePrint(), Boolean(next?.waits_for_fit_of));
  });

  /**
   * Made with another printer source, so on another clock. The server leaves the headline out only
   * then, and for a sample plan beside another source, which asks nothing.
   */
  protected readonly needsNewPlan = computed(
    () => this.page().headline === null && !this.page().is_demo,
  );

  protected readonly awaitsSlice = computed(() => waitsForNewSlice(this.rows()));

  private readonly endIsTentative = computed(
    () =>
      this.awaitsSlice() ||
      this.rows().some((row) => row.times.end_is_tentative) ||
      this.page().projects.some((project) => project.end_is_tentative) ||
      this.page().visits.some((visit) => visit.is_tentative),
  );

  protected readonly ends = computed(() => {
    const { totals, now } = this.page();

    return totals ? endText(totals, now, this.endIsTentative(), this.awaitsSlice()) : null;
  });

  protected readonly split = computed(() => {
    const totals = this.page().totals;

    return totals ? splitParts(totals) : [];
  });

  /** `"If Upper panel fails, no spool can hold a second try."` */
  protected readonly risk = computed(() => {
    const plate = this.page().headline?.risky_plate;

    return plate
      ? {
          text: `If ${plate.name ?? plateLabel(plate)} fails, no spool can hold a second try.`,
          plateId: plate.plate_id,
        }
      : null;
  });

  protected readonly toConfirm = computed(() => {
    const found = this.page().to_confirm;

    if (!found) {
      return null;
    }

    const title = found.plate
      ? `Confirm ${found.plate.name ?? plateLabel(found.plate)}`
      : `${found.prints} prints to confirm`;
    const free =
      found.free_after_g === null
        ? ''
        : `About ${Math.round(Number(found.free_after_g))} g free, by the slicer’s estimate.`;

    return {
      title,
      free,
      link: found.attempt_id ? printerLinks.confirmPrint(found.attempt_id) : printerLinks.confirm,
    };
  });

  protected readonly toWeigh = computed(() => {
    const spools = this.page().to_weigh?.spools ?? [];
    const names = spools.map((spool) => spool.label);
    const last = names.pop();

    if (!last) {
      return null;
    }

    return {
      title: `Weigh ${names.length ? `${names.join(', ')} and ${last}` : last}.`,
      spoolId: spools[0].spool_id,
    };
  });

  protected readonly spools = computed(() =>
    this.page().spools.map((spool) => {
      const plates = this.rows()
        .filter((row) => row.lines.some((line) => line.spool?.spool_id === spool.spool.spool_id))
        .flatMap((row) => row.plate.number ?? []);

      return {
        id: spool.spool.spool_id,
        label: spool.spool.label,
        colour: spool.spool.colour_hex,
        plates: plates.length
          ? `${plates.length === 1 ? 'Plate' : 'Plates'} ${plates.join(', ')}`
          : null,
        lines: spoolLines(spool),
      };
    }),
  );

  protected readonly leftOut = computed(() => {
    const { left_out: count } = this.page();
    const first = this.rows().find((row) => row.place === null);

    return count > 0 ? leftOutTitle(count, first?.plate.name ?? null) : null;
  });

  protected readonly ruleLines = computed(() => rules(this.page().rules, this.data().hours));

  protected readonly projects = computed(() => {
    const { projects, now } = this.page();

    if (projects.length < 2) {
      return [];
    }

    return projects.slice(0, 5).map((project) => ({
      id: project.project_id,
      name: project.name ?? 'Unknown model',
      done: `${project.plates_done} of ${project.plates_total} printed`,
      next: project.next_start_at
        ? `Next ${timeText(
            whenText(project.next_start_at, now),
            this.startIsTentative(project.project_id, project.next_start_at),
            'sentence',
          )}`
        : null,
      end: project.ends_at
        ? `Ends ${timeText(whenText(project.ends_at, now), project.end_is_tentative, 'end')}`
        : 'End unknown',
    }));
  });

  private startIsTentative(projectId: string, startsAt: string): boolean {
    return this.rows().some(
      (row) =>
        row.plate.project_id === projectId &&
        row.times.starts_at === startsAt &&
        row.times.start_is_tentative,
    );
  }

  protected readonly visitLimit = computed(() => (this.viewport.isPhone() ? 4 : 12));

  /** Offline the plan can only be read. */
  protected openPlateMenu(asked: PlateMenuAsked): void {
    if (!this.offline()) {
      void this.plateMenus.open(asked);
    }
  }
}
