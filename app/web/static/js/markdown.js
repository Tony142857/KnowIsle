/* 知屿 KnowIsle Markdown + KaTeX 公式与代码块增强渲染。
 * 渲染流水线：跳过代码块保护 → 提取 $$...$$ 与 $...$ 占位 → marked 解析 →
 * DOMPurify 消毒 → KaTeX 安全渲染（trust: false）→ hljs 高亮 + 代码语言标与复制按钮。
 */
window.ZY = window.ZY || {};
(function () {
  'use strict';

  var ALLOWED_TAGS = [
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
    'p', 'br', 'hr', 'blockquote', 'pre', 'code',
    'ul', 'ol', 'li', 'strong', 'em', 'del', 'a',
    'table', 'thead', 'tbody', 'tr', 'th', 'td',
  ];
  var ALLOWED_ATTR = ['href', 'title', 'target', 'rel', 'colspan', 'rowspan', 'class'];
  var LANG_CLASS_RE = /^language-[a-z0-9_+-]{1,24}$/i;

  if (window.DOMPurify && !window.DOMPurify.__zyHooked) {
    window.DOMPurify.__zyHooked = true;
    DOMPurify.addHook('afterSanitizeAttributes', function (node) {
      if (node.tagName === 'A') {
        node.setAttribute('target', '_blank');
        node.setAttribute('rel', 'noopener');
      }
      if (node.hasAttribute && node.hasAttribute('class')) {
        if (node.tagName === 'CODE') {
          var langs = String(node.getAttribute('class') || '').split(/\s+/).filter(function (cls) {
            return LANG_CLASS_RE.test(cls);
          });
          if (langs.length) node.setAttribute('class', langs.join(' '));
          else node.removeAttribute('class');
        } else {
          node.removeAttribute('class');
        }
      }
    });
  }

  function escapeHtml(s) {
    return s
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function extractMath(src) {
    var tokens = [];
    // 先锁定围栏代码块、行内代码与转义美元符，避免代码中的 $ 被误作数学定界符
    var pattern = /(^|\n)(`{3,}|~{3,})[^\n]*\n[\s\S]*?\n\2[ \t]*(?=\n|$)|(`+)([^`\n]+?)\3|(\\\$)|(\$\$[\s\S]+?\$\$)|(\$[^$\n]+?\$)/g;
    var output = src.replace(pattern, function (full, fenceLead, _fence, ticks, _tickBody, escapedDollar, blockMath, inlineMath) {
      if (fenceLead !== undefined || ticks) return full;
      if (escapedDollar) return full;
      if (blockMath) {
        var blockBody = blockMath.slice(2, -2).trim();
        if (!blockBody) return full;
        var bIdx = tokens.length;
        tokens.push({displayMode: true, tex: blockBody});
        return '@@ZYMATH' + bIdx + '@@';
      }
      if (inlineMath) {
        var inner = inlineMath.slice(1, -1);
        if (!inner.trim() || /^\s/.test(inner) || /\s$/.test(inner) || /\\$/.test(inner)) {
          return full;
        }
        var iIdx = tokens.length;
        tokens.push({displayMode: false, tex: inner});
        return '@@ZYMATH' + iIdx + '@@';
      }
      return full;
    });
    return {text: output, tokens: tokens};
  }

  function renderMathToken(entry) {
    if (window.katex && typeof window.katex.renderToString === 'function') {
      try {
        return window.katex.renderToString(entry.tex, {
          displayMode: entry.displayMode,
          throwOnError: false,
          trust: false,
          strict: 'ignore',
        });
      } catch (e) { /* 公式语法异常回落安全文本 */ }
    }
    var safe = escapeHtml(entry.tex);
    return entry.displayMode ? '<pre><code>' + safe + '</code></pre>' : '<code>' + safe + '</code>';
  }

  function hydrateMath(html, tokens) {
    if (!tokens.length) return html;
    return html.replace(/@@ZYMATH(\d+)@@/g, function (_m, rawIdx) {
      var idx = Number(rawIdx);
      return tokens[idx] ? renderMathToken(tokens[idx]) : '';
    });
  }

  function render(text) {
    if (!text) return '';
    var src = String(text);
    if (typeof marked === 'undefined' || typeof DOMPurify === 'undefined') {
      return '<p>' + escapeHtml(src).replace(/\n/g, '<br>') + '</p>';
    }
    var extracted = extractMath(src);
    var html = marked.parse(extracted.text, {gfm: true, breaks: true});
    var clean = DOMPurify.sanitize(html, {
      ALLOWED_TAGS: ALLOWED_TAGS,
      ALLOWED_ATTR: ALLOWED_ATTR,
    });
    return hydrateMath(clean, extracted.tokens);
  }

  function copyText(text, btn) {
    var done = function () {
      if (!btn) return;
      btn.textContent = '已复制';
      btn.classList.add('is-copied');
      setTimeout(function () {
        btn.textContent = '复制代码';
        btn.classList.remove('is-copied');
      }, 1800);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(function () {});
      return;
    }
    try {
      var ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
      done();
    } catch (e) { /* 忽略不可复制环境 */ }
  }

  function detectLang(codeEl) {
    if (!codeEl || !codeEl.className) return 'TEXT';
    var match = String(codeEl.className).match(/\blanguage-([a-z0-9_+-]+)/i);
    return match ? match[1].toUpperCase() : 'CODE';
  }

  function enhanceCodeBlocks(el) {
    if (!el || !el.querySelectorAll) return;
    el.querySelectorAll('pre').forEach(function (pre) {
      if (pre.parentElement && pre.parentElement.classList &&
          pre.parentElement.classList.contains('code-block-wrap')) {
        return;
      }
      var code = pre.querySelector('code');
      if (!code || !pre.parentNode) return;
      if (pre.setAttribute) pre.setAttribute('data-lenis-prevent', '');
      var wrap = document.createElement('div');
      wrap.className = 'code-block-wrap';
      var header = document.createElement('div');
      header.className = 'code-block-header';
      var lang = document.createElement('span');
      lang.className = 'code-block-lang';
      lang.textContent = detectLang(code);
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'code-block-copy';
      btn.setAttribute('aria-label', '复制代码块内容');
      btn.textContent = '复制代码';
      btn.addEventListener('click', function () {
        copyText(code.textContent || '', btn);
      });
      header.appendChild(lang);
      header.appendChild(btn);
      pre.parentNode.insertBefore(wrap, pre);
      wrap.appendChild(header);
      wrap.appendChild(pre);
    });
  }

  function highlight(el) {
    if (!el) return;
    if (typeof hljs !== 'undefined' && el.querySelectorAll) {
      el.querySelectorAll('pre code').forEach(function (block) {
        if (block.dataset && block.dataset.zyHl) return;
        try {
          hljs.highlightElement(block);
          if (block.dataset) block.dataset.zyHl = '1';
        } catch (e) { /* 单个块失败不影响其余 */ }
      });
    }
    enhanceCodeBlocks(el);
  }

  window.ZY.md = {
    render: render,
    highlight: highlight,
    renderInto: function (el, text) {
      if (!el) return;
      el.innerHTML = render(text);
      highlight(el);
    },
  };
})();
