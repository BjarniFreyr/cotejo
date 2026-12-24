// `bun run lang`: whether every text of the interface has its English in src/lang/en.ts. Exits with 1 if something is missing.
import { readdirSync, readFileSync } from 'node:fs';
import ts from 'typescript';
import { EN } from './src/lang/en.ts';

/** What seems Portuguese and is not a text of the interface: values of the server, and an example that is the same in every language. */
const NOT_TEXT = [/^src\/lang\//, /Sources\.tsx: (?:série|título)$/, /Vocabulary\.tsx: Pará$/, /SettingsDialog\.tsx: Português \(Brasil\)$/];
const PORTUGUESE = /[à-öø-úÀ-ÖØ-Ú]|\s(?:de|do|da|dos|das|em|no|na|com|sem|para|por|que|uma?|os|as|ao|não)(?:\s|$)|^(?:de|do|da|em|no|na|com|sem|para|por|que|uma?|os|as|ao)\s/i;

const used = new Set();
const problems = [];
const keyOf = (t) => (ts.isTemplateExpression(t) ? t.templateSpans.reduce((all, s, i) => `${all}{${i}}${s.literal.text}`, t.head.text) : t.text);
const holes = (text) => [...new Set(text.match(/\{\d+\}/g))].sort().join();

for (const name of readdirSync('src', { recursive: true }).map((f) => `src/${f.replaceAll('\\', '/')}`)) {
  if (!/\.tsx?$/.test(name) || NOT_TEXT.some((r) => r.test(name))) continue;
  const file = ts.createSourceFile(name, readFileSync(name, 'utf8'), ts.ScriptTarget.Latest, true, name.endsWith('x') ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  const say = (node, what) => problems.push(`${name}:${file.getLineAndCharacterOfPosition(node.getStart()).line + 1} ${what}`);
  const visit = (node) => {
    if (ts.isTaggedTemplateExpression(node) && /^trn?$/.test(node.tag.getText())) {
      const key = keyOf(node.template).trim();
      used.add(key);
      if (!Object.hasOwn(EN, key)) say(node, `sem tradução: ${key}`);
      else if (holes(key) !== holes(EN[key])) say(node, `lacunas diferentes: ${key}`);
      if (ts.isTemplateExpression(node.template)) node.template.templateSpans.forEach((s) => visit(s.expression));
      return;
    }
    const text = ts.isJsxText(node) || ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node) ? node.text : ts.isTemplateExpression(node) ? keyOf(node) : '';
    if (PORTUGUESE.test(text) && !ts.isImportDeclaration(node.parent) && !NOT_TEXT.some((r) => r.test(`${name}: ${text.trim()}`))) say(node, `fora de tr: ${text.trim().slice(0, 100)}`);
    ts.forEachChild(node, visit);
  };
  visit(file);
}
for (const key of Object.keys(EN)) if (!used.has(key)) problems.push(`src/lang/en.ts ninguém usa: ${key}`);
console.log(problems.join('\n') || `${used.size} textos, todos em inglês também.`);
process.exit(problems.length ? 1 : 0);
