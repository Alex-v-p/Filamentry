/** `import text from '…/guide.md' with { loader: 'text' }` puts the file into the build. */
declare module '*.md' {
  const text: string;

  export default text;
}
