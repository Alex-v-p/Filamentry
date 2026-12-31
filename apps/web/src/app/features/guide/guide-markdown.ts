/*
 * The small part of Markdown that docs/guide.md uses, read into data that the page draws as
 * elements. Nothing is ever put on the page as HTML.
 *
 * Blocks: "# title", "## heading", "### subheading", paragraphs, "- " and "1. " lists, ``` fences.
 * Inside a line: `code`, **bold** and [links](address). `<!-- section: id -->` names the anchor of
 * the next heading.
 */

export type GuideText =
  | { kind: 'text' | 'code' | 'bold'; text: string }
  | { kind: 'link'; text: string; address: string };

export type GuideBlock =
  | { kind: 'title'; text: string }
  | { kind: 'heading' | 'subheading'; text: string; anchor: string | null }
  | { kind: 'paragraph'; parts: GuideText[] }
  | { kind: 'list'; ordered: boolean; items: GuideText[][] }
  | { kind: 'command'; text: string };

const SECTION_MARK = /^<!-- section: ([a-z-]+) -->$/;

const LIST_ITEM = /^(?:-|\d+\.) /;

const INLINE = /`([^`]+)`|\*\*([^*]+)\*\*|\[([^\]]+)\]\(([^)]+)\)/g;

export function parseGuide(markdown: string): GuideBlock[] {
  const lines = markdown.split(/\r?\n/);
  const blocks: GuideBlock[] = [];
  let anchor: string | null = null;
  let index = 0;

  while (index < lines.length) {
    const line = lines[index].trim();

    index += 1;

    if (!line) {
      continue;
    }

    const mark = SECTION_MARK.exec(line);

    if (mark) {
      anchor = mark[1];
    } else if (line.startsWith('<!--')) {
      continue;
    } else if (line.startsWith('```')) {
      const command: string[] = [];

      while (index < lines.length && !lines[index].trim().startsWith('```')) {
        command.push(lines[index].trim());
        index += 1;
      }

      // Past the closing fence.
      index += 1;
      blocks.push({ kind: 'command', text: command.join('\n') });
    } else if (line.startsWith('# ')) {
      blocks.push({ kind: 'title', text: line.slice(2) });
    } else if (line.startsWith('## ')) {
      blocks.push({ kind: 'heading', text: line.slice(3), anchor });
      anchor = null;
    } else if (line.startsWith('### ')) {
      blocks.push({ kind: 'subheading', text: line.slice(4), anchor });
      anchor = null;
    } else {
      const isList = LIST_ITEM.test(line);
      const gathered = [line];

      // A block goes on until an empty line or something of another kind.
      while (index < lines.length && continues(lines[index].trim(), isList)) {
        gathered.push(lines[index].trim());
        index += 1;
      }

      blocks.push(isList ? list(gathered) : { kind: 'paragraph', parts: inline(gathered) });
    }
  }

  return blocks;
}

function continues(line: string, isList: boolean): boolean {
  const startsOther = !line || /^(#|```|<!--)/.test(line);

  return !startsOther && (isList || !LIST_ITEM.test(line));
}

/** A line without a marker belongs to the item above it. */
function list(lines: readonly string[]): GuideBlock {
  const items: string[][] = [];

  for (const line of lines) {
    if (LIST_ITEM.test(line)) {
      items.push([line.replace(LIST_ITEM, '')]);
    } else {
      items.at(-1)?.push(line);
    }
  }

  return { kind: 'list', ordered: /^\d/.test(lines[0]), items: items.map(inline) };
}

function inline(lines: readonly string[]): GuideText[] {
  const line = lines.join(' ');
  const parts: GuideText[] = [];
  let end = 0;

  for (const match of line.matchAll(INLINE)) {
    const [whole, code, bold, label, address] = match;

    if (match.index > end) {
      parts.push({ kind: 'text', text: line.slice(end, match.index) });
    }

    if (code !== undefined) {
      parts.push({ kind: 'code', text: code });
    } else if (bold !== undefined) {
      parts.push({ kind: 'bold', text: bold });
    } else {
      parts.push({ kind: 'link', text: label, address });
    }

    end = match.index + whole.length;
  }

  if (end < line.length) {
    parts.push({ kind: 'text', text: line.slice(end) });
  }

  return parts;
}
