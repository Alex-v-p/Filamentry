/** Run with node --test. Compare new blockers against the base without enumerating old exceptions. */
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../../../../../../../../', import.meta.url));
const app = 'apps/web/src/app/';
const base = '0c8fa100';

function git(...args) {
  return execFileSync('git', args, { cwd: root, encoding: 'utf8' });
}

function blockers(source) {
  const found = [];
  const lock = /^(?:[\w.]+\.)?(?:isSaving|saving|isBusy|submitting|inFlight)\(\)(?: \|\| null)?$/;
  for (const [button] of source.matchAll(/<button\b(?:[^>"']|"[^"]*"|'[^']*')*>/gs)) {
    if (!/surfaceMain|kind="primary"|type="submit"|class="[^"]*\bpri\b/.test(button)) {
      continue;
    }

    const binding = /\[(?:attr\.)?(?:aria-disabled|disabled|unavailable|busy|saving)\]="([^"]+)"/g;
    for (const [attribute, condition] of button.matchAll(binding)) {
      if (!lock.test(condition)) {
        found.push(attribute);
      }
    }
    if (/\s(?:disabled\b|aria-disabled="true")/.test(button)) {
      found.push(button);
    }
  }

  const guard = /\b(?:save|submit)\w*\([^)]*\)[^{]*\{\s*if\s*\(([^{}]+?)\)\s*\{?\s*return\s*;/g;
  const stop = /invalid|valid\(|[cC]an(Save|Submit)|[mM]issing|[uU]nchanged|[oO]ffline|[sS]elected/;
  for (const [, condition] of source.matchAll(guard)) {
    if (stop.test(condition)) {
      found.push(condition);
    }
  }
  return found;
}

test('the scan recognises dead buttons and silent guards but accepts a real save lock', () => {
  assert.equal(blockers('<button surfaceMain [unavailable]="!valid()">').length, 1);
  assert.equal(blockers('save() { if (!this.canSave()) { return; } }').length, 1);
  assert.deepEqual(blockers('<button type="submit" [saving]="form.saving()">'), []);
});

test('new primary actions explain refusals', () => {
  const files = git('diff', '--name-only', '--diff-filter=AM', base, '--', app).split('\n');
  const added = git('ls-files', '--others', '--exclude-standard', '--', app).split('\n');
  const previous = new Set(git('ls-tree', '-r', '--name-only', base, '--', app).split('\n'));
  const failures = [];

  for (const file of new Set([...files, ...added])) {
    if (!/\.(?:html|ts)$/.test(file) || /\.spec\.ts$|\/generated\//.test(file)) {
      continue;
    }
    const before = previous.has(file) ? blockers(git('show', `${base}:${file}`)) : [];
    for (const blocker of blockers(readFileSync(root + file, 'utf8'))) {
      const match = before.indexOf(blocker);
      if (match === -1) {
        failures.push({ file, blocker });
      } else {
        before.splice(match, 1);
      }
    }
  }

  assert.deepEqual(failures, []);
});
