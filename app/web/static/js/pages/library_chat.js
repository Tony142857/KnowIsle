/* 知屿 KnowIsle v1.5 AI 问答工作台：
 * - 支持可折叠历史问答抽屉（GET /api/chat/history?course_id=...）与只读完整回放；
 * - 支持 URL ?q=... 预填（⌘K 命令面板直达）与空态推荐提问芯片；
 * - 可中止 SSE 流式问答、自动滚动暂停/恢复、失败自动保留问题与额度刷新；
 * - 回答正文内 [chunk_id] 转换为安全可点击的 [1][2] 编号角标并平滑高亮定位下方引用卡。
 */
(function () {
  'use strict';

  var CITE_RE = /\[((?:per|pub)_d\d+_\d{4,})\]/g;

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise(function (resolve, reject) {
      var area = document.createElement('textarea');
      area.value = text;
      area.className = 'sr-only';
      document.body.appendChild(area);
      area.select();
      try {
        if (!document.execCommand('copy')) throw new Error('copy failed');
        resolve();
      } catch (e) {
        reject(e);
      } finally {
        area.remove();
      }
    });
  }

  function hasCiteToken(text) {
    return typeof text === 'string' && /\[((?:per|pub)_d\d+_\d{4,})\]/.test(text);
  }

  window.chatPage = function () {
    var pageDataEl = document.getElementById('page-data');
    var pageData = pageDataEl ? JSON.parse(pageDataEl.textContent) : {};
    var wideDesktop = typeof window !== 'undefined' && window.innerWidth >= 1024;
    return {
      courseId: pageData.course_id,
      courseName: pageData.course_name || '',
      scope: pageData.default_scope || 'personal',
      question: '',
      sending: false,
      composing: false,
      messages: [],
      nextMessageId: 1,
      activeMessage: null,
      controller: null,
      autoScroll: true,
      quota: null,
      quotaError: '',

      historyOpen: wideDesktop,
      historyItems: [],
      historyTotal: 0,
      historyPage: 1,
      historyLoading: false,
      historyError: '',
      activeHistoryId: null,

      starterPrompts: [
        '梳理这门课程的核心知识框架与高频考点',
        '对比本课程重点章节中最容易混淆的核心概念',
        '结合资料给出一个典型题型的完整分析推导过程',
        '考前冲刺阶段建议按什么顺序重点复习哪些章节？',
      ],

      init() {
        var qParam = '';
        if (typeof window !== 'undefined' && window.location && typeof window.location.search === 'string') {
          qParam = new URLSearchParams(window.location.search).get('q') || '';
        }
        if (qParam.trim()) {
          this.question = qParam.trim();
          this.$nextTick(() => {
            if (this.$refs && this.$refs.questionInput && this.$refs.questionInput.focus) {
              this.$refs.questionInput.focus();
            }
          });
        } else if (window.ZY && ZY.drafts) {
          var draft = ZY.drafts.load('chat:' + this.courseId);
          if (draft && typeof draft.question === 'string') this.question = draft.question;
        }

        if (typeof this.$watch === 'function') {
          this.$watch('question', () => this.saveDraft());
        }
        window.addEventListener('zy:session-expired', () => this.saveDraft());
        window.addEventListener('beforeunload', () => this.saveDraft());
        this.loadQuota();
        this.loadHistory(false);
      },

      saveDraft() {
        if (window.ZY && ZY.drafts) ZY.drafts.save('chat:' + this.courseId, {question: this.question});
      },

      rel(iso) {
        return window.ZY && ZY.relTime ? ZY.relTime(iso) : (iso || '').slice(0, 10);
      },

      scopeLabel(value) {
        if (value === 'personal') return '个人库';
        if (value === 'public') return '公共库';
        return '混合';
      },

      async loadQuota() {
        this.quotaError = '';
        try {
          this.quota = await ZY.api.get('/api/users/me/quota');
        } catch (e) {
          this.quotaError = e.message || '额度信息加载失败';
        }
      },

      toggleHistory() {
        this.historyOpen = !this.historyOpen;
      },

      async loadHistory(append) {
        if (this.historyLoading || !this.courseId) return;
        var nextPage = append ? this.historyPage + 1 : 1;
        this.historyLoading = true;
        this.historyError = '';
        try {
          var url = '/api/chat/history?course_id=' + encodeURIComponent(this.courseId) +
            '&page=' + nextPage + '&size=20';
          var data = await ZY.api.get(url);
          var rows = Array.isArray(data && data.items) ? data.items : [];
          this.historyItems = append ? this.historyItems.concat(rows) : rows;
          this.historyTotal = typeof (data && data.total) === 'number' ? data.total : this.historyItems.length;
          this.historyPage = nextPage;
        } catch (e) {
          this.historyError = (e && e.message) || '历史记录加载失败';
        } finally {
          this.historyLoading = false;
        }
      },

      selectHistory(item) {
        if (!item) return;
        if (this.sending) {
          if (window.ZY && ZY.toast) ZY.toast('回答生成中，请先停止后再切换历史记录', 'info');
          return;
        }
        this.activeHistoryId = item.id;
        this.messages = [
          {id: this.nextMessageId++, role: 'user', text: item.question || ''},
          {
            id: this.nextMessageId++,
            role: 'ai',
            question: item.question || '',
            text: item.answer || '',
            citations: Array.isArray(item.citations) ? item.citations : [],
            usage: {
              token_usage: item.token_usage || 0,
              latency_ms: item.latency_ms || 0,
            },
            error: '',
            done: true,
            stopped: false,
            historical: true,
            createdAt: item.created_at || '',
          },
        ];
        this.autoScroll = true;
        if (typeof window !== 'undefined' && window.innerWidth && window.innerWidth < 1024) {
          this.historyOpen = false;
        }
        this.$nextTick(() => {
          var box = this.$refs && this.$refs.msgBox;
          if (box) box.scrollTop = 0;
        });
      },

      quotaText() {
        if (!this.quota) return '';
        if (this.quota.custom_key) return '已配置自定义 Key，不占官方额度';
        var free = this.quota.remaining_free || 0;
        var bonus = this.quota.bonus_balance || 0;
        return '今日剩余 ' + (free + bonus) + ' 次（免费 ' + free + ' + 兑换 ' + bonus + '）';
      },

      scopeText() {
        if (this.scope === 'personal') return '仅检索你在本课程个人知识库中的资料。';
        if (this.scope === 'public') return '仅检索本课程已上架的公共资料。';
        return '同时检索个人资料与公共上架资料，引用会标明来源。';
      },

      httpErrorHint(status) {
        if (status === 401) return '登录已过期，请重新登录后再试';
        if (status === 404) return '课程不存在或无权限访问';
        if (status === 429) return '今日 AI 额度已用完，请明天再试，或前往个人中心兑换额度 / 配置自定义 Key';
        if (status === 422) return '问题或检索范围不符合要求，请检查后重试';
        if (status === 405) return '当前问答请求方式不受支持，请刷新页面后重试';
        if (status >= 500) return 'AI 服务暂时不可用，请稍后重试';
        return '请求失败（HTTP ' + status + '）';
      },

      handleEnter(event) {
        if (event.isComposing || this.composing || event.keyCode === 229 || event.shiftKey) return;
        event.preventDefault();
        this.send();
      },

      onScroll() {
        var el = this.$refs && this.$refs.msgBox;
        if (!el) return;
        this.autoScroll = el.scrollHeight - el.scrollTop - el.clientHeight < 56;
      },

      resumeScroll() {
        this.autoScroll = true;
        this.scrollBottom(true);
      },

      scrollBottom(force) {
        if (!this.autoScroll && !force) return;
        this.$nextTick(() => {
          var el = this.$refs && this.$refs.msgBox;
          if (el) el.scrollTop = el.scrollHeight;
        });
      },

      linkCitations(el, msg) {
        if (!el || !msg || !Array.isArray(msg.citations) || !msg.citations.length) return;
        var indexMap = {};
        for (var i = 0; i < msg.citations.length; i++) {
          var item = msg.citations[i];
          if (item && item.chunk_id && !indexMap[item.chunk_id]) {
            indexMap[item.chunk_id] = i + 1;
          }
        }
        var textNodes = [];
        function walk(node) {
          if (!node) return;
          if (node.nodeType === 3) {
            if (hasCiteToken(node.nodeValue)) textNodes.push(node);
            return;
          }
          if (node.nodeType !== 1) return;
          var tag = (node.tagName || '').toUpperCase();
          if (tag === 'PRE' || tag === 'CODE' || tag === 'BUTTON' || tag === 'A') return;
          if (node.classList && node.classList.contains('katex')) return;
          var children = node.childNodes || [];
          for (var k = 0; k < children.length; k++) walk(children[k]);
        }
        walk(el);

        for (var n = 0; n < textNodes.length; n++) {
          var textNode = textNodes[n];
          var parent = textNode.parentNode;
          if (!parent) continue;
          var raw = textNode.nodeValue || '';
          var frag = document.createDocumentFragment();
          var lastIndex = 0;
          var changed = false;
          CITE_RE.lastIndex = 0;
          var match;
          while ((match = CITE_RE.exec(raw)) !== null) {
            if (match.index > lastIndex) {
              frag.appendChild(document.createTextNode(raw.slice(lastIndex, match.index)));
            }
            var chunkId = match[1];
            var citeNum = indexMap[chunkId];
            if (citeNum) {
              var pill = document.createElement('button');
              pill.type = 'button';
              pill.className = 'cite-pill';
              if (pill.setAttribute) {
                pill.setAttribute('data-cite-msg', String(msg.id));
                pill.setAttribute('data-cite-chunk', chunkId);
                pill.setAttribute('aria-label', '跳转至第 ' + citeNum + ' 条引用');
              }
              if (pill.dataset) {
                pill.dataset.citeMsg = String(msg.id);
                pill.dataset.citeChunk = chunkId;
              }
              pill.textContent = '[' + citeNum + ']';
              frag.appendChild(pill);
              changed = true;
            } else {
              frag.appendChild(document.createTextNode(match[0]));
            }
            lastIndex = match.index + match[0].length;
          }
          if (!changed) continue;
          if (lastIndex < raw.length) {
            frag.appendChild(document.createTextNode(raw.slice(lastIndex)));
          }
          parent.replaceChild(frag, textNode);
        }
      },

      renderMessage(el, msg) {
        if (!el || !msg || !msg.text) return;
        if (window.ZY && ZY.md && ZY.md.renderInto) {
          ZY.md.renderInto(el, msg.text);
        } else {
          el.textContent = msg.text;
        }
        this.linkCitations(el, msg);
      },

      onMessageClick(event) {
        var target = event && event.target && event.target.closest ? event.target.closest('.cite-pill') : null;
        if (!target) return;
        var msgId = (target.dataset && target.dataset.citeMsg) ||
          (target.getAttribute && target.getAttribute('data-cite-msg'));
        var chunkId = (target.dataset && target.dataset.citeChunk) ||
          (target.getAttribute && target.getAttribute('data-cite-chunk'));
        if (msgId && chunkId) this.focusCitation(msgId, chunkId);
      },

      focusCitation(msgId, chunkId) {
        if (!chunkId) return;
        var card = document.getElementById('cite-' + msgId + '-' + chunkId);
        if (!card) return;
        var reduced = window.ZY && ZY.motion && ZY.motion.reduced ? ZY.motion.reduced() : false;
        if (typeof card.scrollIntoView === 'function') {
          card.scrollIntoView({behavior: reduced ? 'auto' : 'smooth', block: 'center'});
        }
        if (window.ZY && ZY.motion && ZY.motion.highlight) {
          ZY.motion.highlight(card);
        }
      },

      async copy(text) {
        if (!text) return;
        try {
          await copyText(text);
          if (window.ZY && ZY.toast) ZY.toast('已复制到剪贴板', 'success');
        } catch (e) {
          if (window.ZY && ZY.toast) ZY.toast('复制失败，请手动选择文本', 'error');
        }
      },

      newChat() {
        if (this.controller) this.controller.abort();
        this.sending = false;
        this.activeMessage = null;
        this.activeHistoryId = null;
        this.messages = [];
        this.question = '';
        if (window.ZY && ZY.drafts) ZY.drafts.remove('chat:' + this.courseId);
        this.autoScroll = true;
        this.$nextTick(() => {
          if (this.$refs && this.$refs.questionInput && this.$refs.questionInput.focus) {
            this.$refs.questionInput.focus();
          }
        });
      },

      stop() {
        if (!this.sending) return;
        if (this.controller) this.controller.abort();
        var ai = this.activeMessage;
        if (ai) {
          ai.done = true;
          ai.stopped = true;
          if (!ai.text && !ai.error) ai.text = '已停止回答。';
        }
        this.sending = false;
        this.activeMessage = null;
        this.controller = null;
      },

      retry(index) {
        if (this.sending) return;
        var ai = this.messages[index];
        if (!ai || ai.role !== 'ai') return;
        var q = ai.question;
        this.messages.splice(index, 1);
        var user = this.messages[index - 1];
        if (user && user.role === 'user' && user.text === q) this.messages.splice(index - 1, 1);
        this.ask(q);
      },

      useStarter(prompt) {
        if (this.sending || !prompt) return;
        this.question = prompt;
        this.send();
      },

      send() {
        var q = this.question.trim();
        if (!q || this.sending) return;
        this.question = '';
        this.ask(q);
      },

      async ask(q) {
        if (!q || this.sending) return;
        if (this.activeHistoryId !== null) {
          this.activeHistoryId = null;
          this.messages = [];
        }
        if (window.ZY && ZY.drafts) ZY.drafts.save('chat:' + this.courseId, {question: q});
        this.sending = true;
        this.autoScroll = true;
        var controller = new AbortController();
        this.controller = controller;
        this.messages.push({id: this.nextMessageId++, role: 'user', text: q});
        this.messages.push({
          id: this.nextMessageId++,
          role: 'ai',
          question: q,
          text: '',
          citations: [],
          usage: null,
          error: '',
          done: false,
          stopped: false,
        });
        var ai = this.messages[this.messages.length - 1];
        this.activeMessage = ai;
        this.scrollBottom();
        var terminal = false;
        try {
          var resp = await fetch('/api/chat', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({question: q, course_id: this.courseId, scope: this.scope}),
            signal: controller.signal,
          });
          if (resp.status === 401) {
            this.question = q;
            this.saveDraft();
            window.dispatchEvent(new CustomEvent('zy:session-expired'));
            var next = location.pathname + location.search + location.hash;
            location.href = '/login?next=' + encodeURIComponent(next);
          }
          if (!resp.ok || !resp.body) {
            var data = await resp.json().catch(() => ({}));
            ai.error = typeof data.detail === 'string' ? data.detail : this.httpErrorHint(resp.status);
            ai.done = true;
            terminal = true;
          } else {
            var reader = resp.body.getReader();
            var decoder = new TextDecoder();
            var buf = '';
            var self = this;
            var handleFrame = function (frame) {
              var lines = frame.split('\n');
              for (var l = 0; l < lines.length; l++) {
                var line = lines[l];
                if (!line.startsWith('data:')) continue;
                var evt;
                try {
                  evt = JSON.parse(line.slice(5).trim());
                } catch (e) {
                  continue;
                }
                if (evt.type === 'token' && !terminal) ai.text += evt.text || '';
                else if (evt.type === 'citations' && !terminal) ai.citations = evt.items || [];
                else if (evt.type === 'done') {
                  ai.usage = evt;
                  ai.done = true;
                  terminal = true;
                } else if (evt.type === 'error') {
                  ai.error = evt.message || '生成出错，请重试';
                  ai.done = true;
                  terminal = true;
                }
                self.scrollBottom();
                if (terminal) break;
              }
            };
            while (!terminal) {
              var chunk = await reader.read();
              if (chunk.done) break;
              buf += decoder.decode(chunk.value, {stream: true}).replace(/\r\n/g, '\n');
              var idx;
              while (!terminal && (idx = buf.indexOf('\n\n')) >= 0) {
                var frame = buf.slice(0, idx);
                buf = buf.slice(idx + 2);
                handleFrame(frame);
              }
            }
            if (!terminal && buf.trim()) handleFrame(buf);
            if (!ai.done) {
              ai.done = true;
              ai.error = '连接在回答完成前中断，请重试';
            } else if (!ai.text && !ai.error && !ai.stopped) {
              ai.error = '未收到回答内容，请重试';
            }
          }
        } catch (e) {
          if (e.name !== 'AbortError') {
            ai.error = '网络错误：' + e.message;
            ai.done = true;
          }
        } finally {
          var wasStopped = ai.stopped;
          var isCurrent = this.activeMessage === ai;
          ai.done = true;
          if (isCurrent) {
            this.sending = false;
            this.activeMessage = null;
            this.controller = null;
            if (ai.error && !wasStopped) {
              this.question = q;
              if (window.ZY && ZY.toast) ZY.toast('回答失败，问题已保留在输入框', 'error');
            }
            if (!ai.error && !wasStopped) {
              this.loadQuota();
              this.loadHistory(false);
            }
          }
          this.scrollBottom();
        }
      },
    };
  };
})();
