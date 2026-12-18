/* post_detail.html 页面交互（CSP 外置，v1.1）。
 * voteBox / favBox 为跨页共享组件，经 alpine:init 注册于 /static/js/components.js。
 * 加载方式：{% block head %} 内同步 <script src>（原因见 board.js 头注）。
 * 局部更新代替整页刷新：评论/回复插入 <template id="comment-node-tpl"> 克隆节点（与 SSR 宏同构），
 * 采纳广播 zy:accepted 事件局部标记，AI 首答/摘要轮询到终态后局部替换卡片。 */
(function () {
  'use strict';

  // 页面数据（模板内 <script type="application/json" id="post-page-data">，CSP 允许的惰性数据块）
  function pageData() {
    const el = document.getElementById('post-page-data');
    if (!el) return {post_id: null, board: '', is_author: false, user: null};
    try { return JSON.parse(el.textContent); }
    catch (e) { return {post_id: null, board: '', is_author: false, user: null}; }
  }

  // 新评论节点：克隆模板 + 填充槽位（正文 Markdown 由调用方 renderInto）
  function buildCommentNode(commentId, canAccept) {
    const pd = pageData();
    const tpl = document.getElementById('comment-node-tpl');
    const node = tpl.content.firstElementChild.cloneNode(true);
    node.id = 'comment-' + commentId;
    node.setAttribute('x-data', 'commentBox(' + commentId + ', 0, 0, true, ' + (canAccept ? 'true' : 'false') + ')');
    const u = pd.user || {nickname: '我', avatar_url: null};
    const avatar = node.querySelector('[data-slot="avatar"]');
    if (u.avatar_url) {
      const img = document.createElement('img');
      img.src = u.avatar_url; img.alt = '';
      img.className = 'w-6 h-6 rounded-full object-cover avatar-ring';
      avatar.replaceWith(img);
    } else {
      avatar.className = 'flex h-6 w-6 items-center justify-center rounded-full border border-brand-border bg-brand-soft text-[10px] font-semibold text-brand-text';
      avatar.textContent = (u.nickname || '我').slice(0, 1);
    }
    node.querySelector('[data-slot="nickname"]').textContent = u.nickname || '我';
    if (pd.is_author) node.querySelector('[data-slot="op-badge"]').hidden = false;
    node.querySelector('[data-slot="time"]').textContent = ZY.relTime(new Date().toISOString());
    return node;
  }

  // 新评论由当前帖主发表：QA 自问自答可采纳但 0 分；求援禁止自响应采纳。
  function newCommentCanAccept() {
    const pd = pageData();
    return !!pd.is_author && pd.board === 'qa';
  }

  function bumpCommentCount() {
    const cnt = document.getElementById('comment-count');
    if (cnt) cnt.textContent = String((parseInt(cnt.textContent, 10) || 0) + 1);
  }

  // 节点所处深度（祖先 .comment-node 数）；与 SSR 宏一致：depth>=4 的子层容器不再缩进
  function nodeDepth(root) {
    let d = 0, p = root.parentElement;
    while (p) {
      if (p.classList && p.classList.contains('comment-node')) d++;
      p = p.parentElement;
    }
    return d;
  }

  // 顶部发表框
  window.commentComposer = function () {
    return {
      content: '', loading: false, error: '',
      init() {
        const draft = ZY.drafts.load('comment:' + pageData().post_id);
        if (draft) this.content = draft.content || '';
        this.$watch('content', () => this.saveDraft());
        window.addEventListener('zy:session-expired', () => this.saveDraft());
      },
      saveDraft() { ZY.drafts.save('comment:' + pageData().post_id, {content: this.content}); },
      async submit() {
        const content = this.content.trim();
        if (!content) { this.error = '评论内容不能为空'; return; }
        this.saveDraft();
        this.loading = true; this.error = '';
        try {
          const pd = pageData();
          const data = await ZY.api.post('/api/posts/' + pd.post_id + '/comments', {content: content});
          const node = buildCommentNode(data.comment_id, newCommentCanAccept());
          let list = document.getElementById('comment-list');
          if (!list) {
            // 原为「暂无评论」空态：换成列表容器
            list = document.createElement('div');
            list.id = 'comment-list';
            list.className = 'mt-4 space-y-3';
            const empty = document.getElementById('comment-empty');
            if (empty) empty.replaceWith(list);
            else this.$root.parentElement.appendChild(list);
          }
          list.appendChild(node);
          if (window.ZY.motion) ZY.motion.update(node);
          ZY.md.renderInto(node.querySelector('[data-slot="body"]'), content);
          this.content = '';
          ZY.drafts.remove('comment:' + pd.post_id);
          bumpCommentCount();
          ZY.toast('评论发表成功', 'success');
        } catch (e) { this.error = e.message; }
        finally { this.loading = false; }
      },
    };
  };

  // 单条评论：点赞 + 楼内回复 + 采纳
  window.commentBox = function (commentId, score, myVote, loggedIn, canAccept, eligible) {
    return {
      score: score, myVote: myVote, loading: false, error: '', closed: !!pageData().closed,
      canAccept: canAccept, initiallyAcceptable: eligible === undefined ? canAccept : eligible,
      replyOpen: false, replyContent: '', replyError: '',
      init() {
        const draft = ZY.drafts.load('reply:' + commentId);
        if (draft) this.replyContent = draft.content || '';
        this.$watch('replyContent', () => this.saveReplyDraft());
        window.addEventListener('zy:session-expired', () => this.saveReplyDraft());
      },
      saveReplyDraft() { ZY.drafts.save('reply:' + commentId, {content: this.replyContent}); },
      report() { return ZY.report('comment', commentId); },
      handleAccepted(detail) {
        const pd = pageData();
        if (pd.board === 'bounty') pd.settled = true;
        this.canAccept = pd.board === 'qa' && this.initiallyAcceptable && detail.commentId !== commentId;
        if (detail.commentId !== commentId) {
          this.$root.classList.remove('border-brand-border', 'ring-1', 'ring-brand-border');
          const badge = this.$root.querySelector(':scope > .comment-head [data-slot="accepted-badge"]');
          if (badge) badge.hidden = true;
        }
      },
      async vote(value) {
        if (!loggedIn) { window.location.href = '/login'; return; }
        this.loading = true; this.error = '';
        try {
          const data = await ZY.api.post('/api/votes', {target_type: 'comment', target_id: commentId, value: value});
          this.score = data.score; this.myVote = data.my_vote;
        } catch (e) { this.error = e.message; }
        finally { this.loading = false; }
      },
      async reply() {
        if (this.closed) { this.replyError = '帖子已关闭，无法回复'; return; }
        const content = this.replyContent.trim();
        if (!content) { this.replyError = '回复内容不能为空'; return; }
        this.saveReplyDraft();
        this.loading = true; this.replyError = '';
        try {
          const pd = pageData();
          const data = await ZY.api.post('/api/posts/' + pd.post_id + '/comments',
            {content: content, parent_id: commentId});
          const node = buildCommentNode(data.comment_id, newCommentCanAccept());
          let wrap = this.$root.querySelector(':scope > .comment-children');
          if (!wrap) {
            wrap = document.createElement('div');
            wrap.className = 'comment-children mt-3 space-y-3' +
              (nodeDepth(this.$root) < 4 ? ' ml-4 comment-thread-line pl-4' : '');
            this.$root.appendChild(wrap);
          }
          wrap.appendChild(node);
          ZY.md.renderInto(node.querySelector('[data-slot="body"]'), content);
          this.replyContent = ''; this.replyOpen = false;
          ZY.drafts.remove('reply:' + commentId);
          bumpCommentCount();
          ZY.toast('回复成功', 'success');
        } catch (e) { this.replyError = e.message; }
        finally { this.loading = false; }
      },
      async accept() {
        this.loading = true; this.error = '';
        try {
          const data = await ZY.api.post('/api/posts/comments/' + commentId + '/accept', {});
          // 局部标记本卡：brand 边框 + 已采纳徽章；广播事件让其余评论隐藏采纳按钮、帖头亮徽章
          this.$root.classList.add('border-brand-border', 'ring-1', 'ring-brand-border');
          const badge = this.$root.querySelector(':scope > .comment-head [data-slot="accepted-badge"]');
          if (badge) badge.hidden = false;
          window.dispatchEvent(new CustomEvent('zy:accepted', {detail: {commentId: commentId}}));
          if (window.ZY && window.ZY.motion && typeof window.ZY.motion.celebrate === 'function') {
            window.ZY.motion.celebrate({particleCount: 36, spread: 52});
          }
          ZY.toast(data.score_granted ? ('已采纳，对方获得 ' + data.score_granted + ' 贡献分') : '已采纳', 'success');
        } catch (e) { this.error = e.message; }
        finally { this.loading = false; }
      },
    };
  };

  // ---- AI 首答 / 摘要：轮询到终态后局部替换卡片 ----

  function aiCardHeader(title, palette) {
    // palette: 'brand'（问答首答）| 'accent'（经验摘要）
    const head = document.createElement('div');
    head.className = 'flex flex-wrap items-center gap-2';
    const badge = document.createElement('span');
    badge.className = 'badge ' + (palette === 'accent' ? 'badge-accent' : 'badge-brand');
    badge.textContent = 'AI';
    const h = document.createElement('h2');
    h.className = 'font-display text-sm font-semibold text-primary';
    h.textContent = title;
    const note = document.createElement('span');
    note.className = 'badge ' + (palette === 'accent' ? 'badge-slate' : 'badge-accent');
    note.textContent = 'AI 生成，仅供参考';
    head.append(badge, h, note);
    return head;
  }

  function renderCitationsGrid(root, citations) {
    const wrap = document.createElement('div');
    wrap.className = 'mt-5 border-t border-brand-border pt-4';
    const label = document.createElement('p');
    label.className = 'text-xs font-semibold text-secondary';
    label.textContent = '引用来源';
    const grid = document.createElement('div');
    grid.className = 'mt-2.5 grid gap-2.5 sm:grid-cols-2';
    citations.forEach((c, idx) => {
      const a = document.createElement('a');
      a.href = '/documents/' + c.document_id + '/source#' + c.chunk_id;
      a.className = 'cite-card block p-3.5 text-xs';
      const head = document.createElement('div');
      head.className = 'flex items-center gap-2';
      const num = document.createElement('span');
      num.className = 'cite-index-badge';
      num.textContent = String(idx + 1);
      const id = document.createElement('span');
      id.className = 'font-mono text-muted';
      id.textContent = c.chunk_id;
      head.append(num, id);
      const loc = document.createElement('p');
      loc.className = 'mt-1.5 font-medium text-secondary';
      loc.textContent = (c.chapter || '') + (c.section ? ' · ' + c.section : '') +
        (c.page_num !== null && c.page_num !== undefined ? ' · 第 ' + c.page_num + ' 页' : '');
      const up = document.createElement('p');
      up.className = 'mt-0.5 text-muted';
      up.textContent = '资料由 ' + (c.uploader || '') + ' 上传';
      a.append(head, loc, up);
      grid.appendChild(a);
    });
    wrap.append(label, grid);
    root.appendChild(wrap);
  }

  // AI 首答终态：done 渲染正文 + 引用网格（[chunk_id] 转为溯源链接，与 SSR ai_segments 同构）；
  // failed 换失败文案卡
  function renderAiResult(root, data) {
    root.className = 'mt-6 ai-card-brand p-6 animate-fade-up';
    root.textContent = '';
    root.appendChild(aiCardHeader('AI 助教首答', 'brand'));
    let md = data.ai_first_answer || '';
    for (const c of data.ai_citations || []) {
      md = md.split('[' + c.chunk_id + ']')
        .join('[\\[' + c.chunk_id + '\\]](/documents/' + c.document_id + '/source#' + c.chunk_id + ')');
    }
    const body = document.createElement('div');
    body.className = 'md-body mt-3.5 text-sm leading-7 text-primary';
    root.appendChild(body);
    ZY.md.renderInto(body, md);
    if (window.ZY.motion) ZY.motion.update(root);
    if (data.ai_citations && data.ai_citations.length) renderCitationsGrid(root, data.ai_citations);
  }

  function renderSummaryResult(root, data) {
    root.className = 'mt-6 ai-card-accent p-6 animate-fade-up';
    root.textContent = '';
    root.appendChild(aiCardHeader('AI 摘要', 'accent'));
    const body = document.createElement('div');
    body.className = 'md-body mt-3.5 text-sm leading-7 text-primary';
    root.appendChild(body);
    ZY.md.renderInto(body, data.ai_summary);
    if (window.ZY.motion) ZY.motion.update(root);
  }

  function asyncPoll(postId, kind, initialStatus) {
    const field = kind === 'answer' ? 'ai_answer_status' : 'ai_summary_status';
    return {
      status: initialStatus || 'pending', error: '', timer: null, deadline: 0,
      refreshing: false, timedOut: false,
      start() {
        if (this.status === 'pending') this.startTimer();
      },
      startTimer() {
        clearInterval(this.timer);
        this.deadline = Date.now() + 120000;
        this.timedOut = false;
        this.timer = setInterval(() => {
          if (Date.now() >= this.deadline) {
            this.stop(); this.timedOut = true; return;
          }
          this.refresh(true);
        }, 3000);
      },
      stop() { clearInterval(this.timer); this.timer = null; },
      async refresh(automatic) {
        if (this.refreshing) return;
        this.refreshing = true;
        if (!automatic) this.error = '';
        try {
          // 轮询只读取状态与结果，不重复计入浏览量（count_view=false 为后端显式约定）
          const data = await ZY.api.get('/api/posts/' + postId + '?count_view=false');
          this.status = data[field] || 'failed';
          if (this.status === 'pending') return;
          this.stop();
          if (this.status === 'done') {
            if (kind === 'answer') renderAiResult(this.$root, data);
            else renderSummaryResult(this.$root, data);
          }
        } catch (e) {
          if (!automatic) this.error = e.message;
        } finally { this.refreshing = false; }
      },
      async retry() {
        if (this.refreshing) return;
        this.refreshing = true; this.error = '';
        try {
          await ZY.api.post('/api/posts/' + postId + '/ai-retry', {kind: kind});
          this.status = 'pending';
          this.startTimer();
        } catch (e) { this.error = e.message; }
        finally { this.refreshing = false; }
      },
    };
  }

  window.aiPoll = function (postId, kind, status) { return asyncPoll(postId, kind || 'answer', status); };
  window.summaryPoll = function (postId, status) { return asyncPoll(postId, 'summary', status); };

  // 精华标记开关（v0.7）：POST /api/admin/posts/{id}/feature（管理员/共建者）
  window.featureBox = function (postId, featured) {
    return {
      featured: featured, loading: false, error: '',
      async toggle() {
        this.loading = true; this.error = '';
        try {
          const data = await ZY.api.post('/api/admin/posts/' + postId + '/feature', {featured: !this.featured});
          this.featured = data.featured;
          ZY.toast(this.featured ? '已设为精华' : '已取消精华', 'success');
        } catch (e) { this.error = e.message; }
        finally { this.loading = false; }
      },
    };
  };
})();
