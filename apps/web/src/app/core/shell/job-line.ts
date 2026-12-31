import type { BackgroundJob } from './shell-sources';

export interface JobLine {
  title: string;

  hint: string;

  path: string;
}

/** The line on top of the menu while something runs on the server (board P9.10). */
export function jobLine(jobs: readonly BackgroundJob[]): JobLine | null {
  if (jobs.length === 0) {
    return null;
  }

  if (jobs.length > 1) {
    return { title: `${jobs.length} jobs running`, hint: 'Opens Activity', path: '/activity' };
  }

  const job = jobs[0];
  const progress = job.percent === null ? 'progress unknown' : `${Math.floor(job.percent)} %`;

  return { title: `${job.label}, ${progress}`, hint: `Opens ${job.pageName}`, path: job.path };
}
