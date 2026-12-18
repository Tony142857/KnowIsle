import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { icons } from 'lucide';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const templatePath = path.resolve(__dirname, '../../app/web/templates/_icons.html');

/**
 * 显式将全站既有 _icons.html 键名映射到 Lucide 官方标准化 24x24 (stroke-width="1.75") 图标。
 * 保持全站 83 枚既有键名 100% 零断链，并剔除 <text> 等粗糙混拼节点。
 */
const ICON_MAP = {
  'lighthouse': { icon: 'TowerControl' },
  'bell': { icon: 'Bell' },
  'menu': { icon: 'Menu' },
  'x': { icon: 'X' },
  'search': { icon: 'Search' },
  'chevron-right': { icon: 'ChevronRight' },
  'chevron-left': { icon: 'ChevronLeft' },
  'chevron-down': { icon: 'ChevronDown' },
  'chevron-up': { icon: 'ChevronUp' },
  'arrow-left': { icon: 'ArrowLeft' },
  'arrow-right': { icon: 'ArrowRight' },
  'arrow-up': { icon: 'ArrowUp' },
  'arrow-down': { icon: 'ArrowDown' },
  'thumb-up': { icon: 'ThumbsUp' },
  'thumb-down': { icon: 'ThumbsDown' },
  'star': { icon: 'Star' },
  'star-solid': { icon: 'Star', solid: true },
  'bookmark': { icon: 'Bookmark' },
  'check': { icon: 'Check' },
  'check-circle': { icon: 'CircleCheck' },
  'warn': { icon: 'TriangleAlert' },
  'info': { icon: 'Info' },
  'lock': { icon: 'Lock' },
  'key': { icon: 'KeyRound' },
  'user': { icon: 'User' },
  'users': { icon: 'Users' },
  'book': { icon: 'Book' },
  'book-open': { icon: 'BookOpen' },
  'file': { icon: 'File' },
  'file-text': { icon: 'FileText' },
  'file-pdf': { icon: 'FileText' },
  'file-word': { icon: 'FileType' },
  'file-ppt': { icon: 'Presentation' },
  'file-md': { icon: 'FileCode2' },
  'folder': { icon: 'Folder' },
  'folder-lines': { icon: 'FolderOpen' },
  'upload': { icon: 'Upload' },
  'download': { icon: 'Download' },
  'eye': { icon: 'Eye' },
  'clock': { icon: 'Clock' },
  'tag': { icon: 'Tag' },
  'comment': { icon: 'MessageCircle' },
  'message': { icon: 'MessageSquareText' },
  'chat': { icon: 'MessagesSquare' },
  'sparkles': { icon: 'Sparkles' },
  'sparkles-fill': { icon: 'Sparkles', solid: true },
  'question': { icon: 'CircleHelp' },
  'map': { icon: 'Map' },
  'gift': { icon: 'Gift' },
  'graduation-cap': { icon: 'GraduationCap' },
  'graduation-cap-plus': { icon: 'BookPlus' },
  'building': { icon: 'Building2' },
  'trophy': { icon: 'Trophy' },
  'clipboard': { icon: 'ClipboardList' },
  'inbox': { icon: 'Inbox' },
  'list': { icon: 'List' },
  'link': { icon: 'Link2' },
  'send': { icon: 'Send' },
  'plus': { icon: 'Plus' },
  'shield': { icon: 'Shield' },
  'shield-check': { icon: 'ShieldCheck' },
  'gear': { icon: 'Settings' },
  'chart': { icon: 'ChartColumn' },
  'flag': { icon: 'Flag' },
  'home': { icon: 'Home' },
  'dot': { icon: 'Circle', dot: true },
  'sun': { icon: 'Sun' },
  'moon': { icon: 'Moon' },
  'command': { icon: 'Command' },
  'copy': { icon: 'Copy' },
  'history': { icon: 'History' },
  'grid': { icon: 'LayoutGrid' },
  'layout-list': { icon: 'LayoutList' },
  'award': { icon: 'Award' },
  'sliders': { icon: 'SlidersHorizontal' },
  'external-link': { icon: 'ExternalLink' },
  'logout': { icon: 'LogOut' },
  'edit': { icon: 'SquarePen' },
  'panel-left': { icon: 'PanelLeft' },
  'refresh': { icon: 'RefreshCw' },
  'stop': { icon: 'Square' },
  'trash': { icon: 'Trash2' },
  'compass': { icon: 'Compass' },
};

const SKIP_ATTRS = new Set(['key']);

function escapeAttr(val) {
  return String(val).replace(/&/g, '&amp;').replace(/"/g, '&quot;');
}

function renderNode([tag, attrs]) {
  const parts = [];
  for (const [k, v] of Object.entries(attrs || {})) {
    if (SKIP_ATTRS.has(k) || v === undefined || v === null) continue;
    parts.push(`${k}="${escapeAttr(v)}"`);
  }
  return `<${tag} ${parts.join(' ')}/>`;
}

function buildMarkup(spec) {
  if (spec.dot) {
    return '<circle cx="12" cy="12" r="5" fill="currentColor" stroke="none"/>';
  }
  const nodes = icons[spec.icon];
  if (!Array.isArray(nodes) || !nodes.length) {
    throw new Error(`Missing Lucide icon "${spec.icon}"`);
  }
  const rendered = nodes.map(([tag, attrs]) => {
    if (spec.solid) {
      return renderNode([tag, { ...attrs, fill: 'currentColor', stroke: 'none' }]);
    }
    return renderNode([tag, attrs]);
  });
  return rendered.join('');
}

function extractTemplateKeys(html) {
  const keys = [];
  const re = /^\s*'([a-z0-9-]+)':\s*'/gm;
  let match;
  while ((match = re.exec(html)) !== null) {
    keys.push(match[1]);
  }
  return keys;
}

function generateMacro(resolved) {
  const lines = [
    '{# 全站图标字典宏（v1.6 由 frontend/scripts/extract-lucide.mjs 从 Lucide 官方矢量包统一生成，1.75px 线条体系）。',
    '   严禁手写混拼或内含 <text> 节点，100% 保留既有 83 枚键名零断链。 #}',
    "{% macro icon(name, cls='w-5 h-5') %}",
    '{% set _icons = {',
  ];
  for (const [name, markup] of resolved) {
    const escaped = markup.replace(/'/g, "\\'");
    lines.push(`  '${name}': '${escaped}',`);
  }
  lines.push(
    '} %}',
    '{% set _markup = _icons.get(name) %}',
    '{% if _markup is none %}',
    '<!-- ⚠ _icons.html：未知图标名「{{ name }}」，请检查拼写或在 frontend/scripts/extract-lucide.mjs 中补充 -->',
    '{% else %}',
    '<svg class="{{ cls }}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"',
    '     stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{{ _markup|safe }}</svg>',
    '{% endif %}',
    '{% endmacro %}',
    ''
  );
  return lines.join('\n');
}

const args = new Set(process.argv.slice(2));
const currentHtml = fs.readFileSync(templatePath, 'utf8');
const existingKeys = extractTemplateKeys(currentHtml);

const missingFromMap = existingKeys.filter((k) => !(k in ICON_MAP));
if (missingFromMap.length) {
  throw new Error(`ICON_MAP missing existing keys: ${missingFromMap.join(', ')}`);
}

const resolved = [];
for (const key of Object.keys(ICON_MAP)) {
  const markup = buildMarkup(ICON_MAP[key]);
  if (/<text\b/i.test(markup)) {
    throw new Error(`Icon "${key}" contains disallowed <text> node`);
  }
  resolved.push([key, markup]);
}

if (args.has('--write')) {
  fs.writeFileSync(templatePath, generateMacro(resolved), 'utf8');
  console.log(`Wrote ${resolved.length} Lucide icons to ${templatePath}`);
} else {
  console.log(`Verified ${resolved.length} Lucide icon mappings (existing keys: ${existingKeys.length}, 0 errors)`);
}
