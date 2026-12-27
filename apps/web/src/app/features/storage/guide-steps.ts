/*
 * The numbered steps of "How to back up" and "How to restore" (boards F26.5, F26.6 and F26.21).
 * The commands are text to copy: the page runs none of them.
 */
import type { BackupChoice } from './backup-words';

export type GuideKind = 'backup' | 'restore' | 'new-server';

export interface GuideStep {
  text: string;

  command?: string;
}

/** As in the guide, where the owner has no backup on this server to name. */
const EXAMPLE_BACKUP = '2026-01-15-0300';

const OPEN_TERMINAL = 'Open a terminal on the server, in the Filamentry folder.';

/** `chosen` is the backup to go back to; null while none is chosen. */
export function guideSteps(
  kind: GuideKind,
  chosen: Pick<BackupChoice, 'name' | 'whose'> | null,
): GuideStep[] {
  switch (kind) {
    case 'backup':
      return [
        { text: OPEN_TERMINAL },
        { text: 'Run this:', command: './scripts/backup' },
        { text: 'Copy the new folder in “backups” to another disk.' },
        {
          text:
            'Keep a copy of your installation settings there too. They aren’t in the backup, ' +
            'because they hold the access code.',
        },
        {
          text:
            'Copy these steps as well. If the server breaks, you find them in “docs/guide.md” ' +
            'in the Filamentry repository.',
        },
        { text: 'Come back here: the date changes within a minute.' },
      ];

    case 'restore':
      return [
        { text: OPEN_TERMINAL },
        { text: 'To keep today’s changes, back up first:', command: './scripts/backup' },
        chosen
          ? {
              text:
                'Run this. It checks the backup, and only replaces your data when everything ' +
                'in it works:',
              command: `./scripts/restore ${chosen.name}`,
            }
          : { text: 'Choose a backup above to see the command.' },
        {
          text:
            chosen?.whose === 'other_data'
              ? 'Sign in with the password of that data. Previews are made again by themselves.'
              : 'Sign in with the password you had then. Previews are made again by themselves.',
        },
      ];

    case 'new-server':
      return [
        { text: 'Install Filamentry on the new server, the same version or a newer one.' },
        { text: 'Put your copy of the installation settings in place.' },
        { text: 'Copy the backup folder into “backups”.' },
        {
          text: 'Run this, with the name of that folder:',
          command: `./scripts/restore ${EXAMPLE_BACKUP}`,
        },
        {
          text:
            'Open Filamentry and sign in with the password you had then. You don’t have to set ' +
            'it up first.',
        },
        {
          text:
            'Stop using the old server once this one works. Two servers that go on with the same ' +
            'data can’t be told apart.',
        },
      ];
  }
}

export function stepsAsText(steps: readonly GuideStep[]): string {
  return steps
    .map(({ text, command }, index) => {
      const line = `${index + 1}. ${text}`;

      return command ? `${line}\n   ${command}` : line;
    })
    .join('\n');
}
