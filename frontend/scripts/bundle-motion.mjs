import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import esbuild from 'esbuild';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const entryPoint = path.resolve(__dirname, '../src/scripts/entry.js');
const outfile = path.resolve(__dirname, '../../app/web/static/dist/fx.min.js');

fs.mkdirSync(path.dirname(outfile), { recursive: true });

await esbuild.build({
  entryPoints: [entryPoint],
  outfile,
  bundle: true,
  minify: true,
  format: 'iife',
  target: ['es2020'],
  legalComments: 'none',
  charset: 'utf8',
});

const stat = fs.statSync(outfile);
console.log(`Built ${path.relative(process.cwd(), outfile)} (${stat.size} bytes)`);
