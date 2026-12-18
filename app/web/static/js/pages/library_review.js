/* 知屿 KnowIsle v1.5 复习工具：
 * - 课程与至多 50 章节范围控制、请求序号竞态保护、失败恢复；
 * - 复习大纲（KaTeX + 代码块复制 + 洁净打印）；
 * - 交互式考点自测（单选实时判分、正误反馈、实时得分与正确率进度条、重做、原文回链）。
 */
(function () {
  'use strict';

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

  window.reviewPage = function (presetCourseId) {
    return {
      courseKey: '',
      personalCourses: [],
      publicCourses: [],
      coursesLoading: false,
      coursesError: '',
      publicCoursesError: '',
      chapters: [],
      chaptersLoading: false,
      chaptersError: '',
      selectedChapters: [],
      selectionError: '',
      chapterRequest: 0,

      outlineState: 'idle',
      outline: '',
      outlineError: '',
      outlineUsage: null,
      outlineRequest: 0,

      quizChapterId: '',
      quizCount: 5,
      quizState: 'idle',
      quizError: '',
      questions: [],
      quizRequest: 0,
      picked: {},
      checked: {},
      expanded: {},
      shortNotes: {},
      _celebrated: false,

      httpErrorHint(status, detail) {
        if (detail) return detail;
        if (status === 404) return '课程不存在或无权限访问';
        if (status === 429) return '今日 AI 额度已用完，请明天再试（或在个人中心配置自定义 Key）';
        if (status === 502) return 'AI 服务暂时不可用，请稍后重试';
        return '请求失败（HTTP ' + status + '）';
      },

      async init() {
        if (this.coursesLoading) return;
        this.coursesLoading = true;
        this.coursesError = '';
        this.publicCoursesError = '';
        var results = await Promise.allSettled([
          ZY.api.get('/api/library/'),
          ZY.api.get('/api/courses?size=100'),
        ]);
        var libResult = results[0];
        var pubResult = results[1];
        if (libResult.status === 'fulfilled') {
          var mine = [];
          var sems = libResult.value.semesters || [];
          for (var i = 0; i < sems.length; i++) mine.push.apply(mine, sems[i].courses || []);
          mine.push.apply(mine, libResult.value.uncategorized_courses || []);
          this.personalCourses = mine;
        } else {
          this.coursesError = libResult.reason.message || '个人课程加载失败';
        }
        if (pubResult.status === 'fulfilled') {
          this.publicCourses = pubResult.value.items || [];
        } else {
          this.publicCoursesError = '公共课程加载失败：' + (pubResult.reason.message || '请重试');
        }
        if (!this.coursesError && presetCourseId != null) this.preset(presetCourseId);
        this.coursesLoading = false;
      },

      preset(courseId) {
        var key = this.personalCourses.some((c) => c.id === courseId)
          ? 'personal:' + courseId
          : (this.publicCourses.some((c) => c.id === courseId) ? 'public:' + courseId : '');
        if (key) {
          this.courseKey = key;
          this.onCourseChange();
        }
      },

      courseId() {
        return this.courseKey ? Number(this.courseKey.split(':')[1]) : null;
      },

      chatHref() {
        var id = this.courseId();
        return id ? '/library/chat?course_id=' + id : '/library';
      },

      toggleChapter(id) {
        var i = this.selectedChapters.indexOf(id);
        if (i >= 0) {
          this.selectedChapters.splice(i, 1);
          this.selectionError = '';
        } else if (this.selectedChapters.length >= 50) {
          this.selectionError = '最多选择 50 个章节，请先取消部分选择';
        } else {
          this.selectedChapters.push(id);
          this.selectionError = '';
        }
      },

      selectAll() {
        this.selectedChapters = this.chapters.slice(0, 50).map((ch) => ch.id);
        this.selectionError = this.chapters.length > 50 ? '章节超过 50 个，已选择前 50 个' : '';
      },

      clearChapters() {
        this.selectedChapters = [];
        this.selectionError = '';
      },

      optionLetter(j) {
        return String.fromCharCode(65 + j);
      },

      correctIndex(q) {
        if (!q || q.type !== 'single_choice') return -1;
        var ans = String(q.answer || '').trim().toUpperCase();
        var idx = ans.charCodeAt(0) - 65;
        return idx >= 0 && idx < 4 ? idx : -1;
      },

      pick(i, j) {
        if (this.checked[i]) return;
        this.picked[i] = this.picked[i] === j ? null : j;
      },

      isCorrect(q, i) {
        return Boolean(this.checked[i]) && this.picked[i] === this.correctIndex(q);
      },

      optionState(q, i, j) {
        if (this.checked[i]) {
          var right = this.correctIndex(q);
          if (j === right) return 'correct';
          if (this.picked[i] === j && j !== right) return 'wrong';
          return 'dim';
        }
        return this.picked[i] === j ? 'selected' : 'idle';
      },

      optionClass(q, i, j) {
        var state = this.optionState(q, i, j);
        if (state === 'correct') return 'quiz-option-correct';
        if (state === 'wrong') return 'quiz-option-wrong';
        if (state === 'selected') return 'quiz-option-selected';
        if (state === 'dim') return 'quiz-option-dim';
        return '';
      },

      _maybeCelebrate() {
        if (this._celebrated) return;
        var stats = this.quizStats();
        if (stats.totalChoice > 0 && stats.graded === stats.totalChoice && stats.accuracy >= 80) {
          this._celebrated = true;
          if (window.ZY && window.ZY.motion && window.ZY.motion.celebrate) {
            window.ZY.motion.celebrate();
          }
        }
      },

      checkQuestion(i) {
        if (this.picked[i] == null) return;
        this.checked[i] = true;
        this.expanded[i] = true;
        this._maybeCelebrate();
      },

      toggleExplain(i) {
        this.expanded[i] = !this.expanded[i];
      },

      submitAll() {
        for (var i = 0; i < this.questions.length; i++) {
          var q = this.questions[i];
          if (q && q.type === 'single_choice') {
            this.checked[i] = true;
          }
          this.expanded[i] = true;
        }
        this._maybeCelebrate();
      },

      resetQuiz() {
        this.picked = {};
        this.checked = {};
        this.expanded = {};
        this.shortNotes = {};
        this._celebrated = false;
      },

      quizStats() {
        var totalChoice = 0;
        var answered = 0;
        var graded = 0;
        var correct = 0;
        for (var i = 0; i < this.questions.length; i++) {
          var q = this.questions[i];
          if (!q || q.type !== 'single_choice') continue;
          totalChoice += 1;
          if (this.picked[i] != null) answered += 1;
          if (this.checked[i]) {
            graded += 1;
            if (this.picked[i] === this.correctIndex(q)) correct += 1;
          }
        }
        var accuracy = graded > 0 ? Math.round((correct * 100) / graded) : 0;
        return {
          totalChoice: totalChoice,
          answered: answered,
          graded: graded,
          correct: correct,
          accuracy: accuracy,
        };
      },

      async onCourseChange() {
        var request = ++this.chapterRequest;
        this.outlineRequest += 1;
        this.quizRequest += 1;
        this.chapters = [];
        this.selectedChapters = [];
        this.selectionError = '';
        this.chaptersError = '';
        this.quizChapterId = '';
        this.questions = [];
        this.quizState = 'idle';
        this.resetQuiz();
        this.outlineState = 'idle';
        this.outline = '';
        this.outlineError = '';
        if (!this.courseKey) return;
        var parts = this.courseKey.split(':');
        var scope = parts[0];
        var id = parts[1];
        var url = scope === 'personal'
          ? '/api/library/courses/' + id + '/chapters'
          : '/api/courses/' + id + '/chapters';
        this.chaptersLoading = true;
        try {
          var data = await ZY.api.get(url);
          if (request !== this.chapterRequest) return;
          var flat = [];
          var walk = function (nodes, depth) {
            var list = nodes || [];
            for (var k = 0; k < list.length; k++) {
              var n = list[k];
              flat.push({id: n.id, label: '　'.repeat(depth) + n.title});
              walk(n.children, depth + 1);
            }
          };
          walk(data.items, 0);
          this.chapters = flat;
        } catch (e) {
          if (request === this.chapterRequest) this.chaptersError = e.message || '章节加载失败';
        } finally {
          if (request === this.chapterRequest) this.chaptersLoading = false;
        }
      },

      retryChapters() {
        this.onCourseChange();
      },

      async generateOutline() {
        var courseId = this.courseId();
        if (!courseId || this.outlineState === 'loading') return;
        if (this.selectedChapters.length > 50) {
          this.outlineError = '最多选择 50 个章节';
          this.outlineState = 'error';
          return;
        }
        var request = ++this.outlineRequest;
        var key = this.courseKey;
        this.outlineState = 'loading';
        this.outlineError = '';
        try {
          var data = await ZY.api.post('/api/review/outline', {
            course_id: courseId,
            chapter_ids: this.selectedChapters.length ? this.selectedChapters : null,
          });
          if (request !== this.outlineRequest || key !== this.courseKey) return;
          this.outline = data.outline || '';
          this.outlineUsage = {token_usage: data.token_usage, latency_ms: data.latency_ms};
          this.outlineState = this.outline ? 'done' : 'error';
          if (!this.outline) this.outlineError = '未生成有效大纲，请重试';
        } catch (e) {
          if (request !== this.outlineRequest) return;
          this.outlineError = this.httpErrorHint(e.status, e.message);
          this.outlineState = 'error';
        }
      },

      async copyOutline() {
        if (!this.outline) return;
        try {
          await copyText(this.outline);
          if (window.ZY && ZY.toast) ZY.toast('复习大纲已复制', 'success');
        } catch (e) {
          if (window.ZY && ZY.toast) ZY.toast('复制失败，请手动选择大纲', 'error');
        }
      },

      printOutline() {
        if (!this.outline) return;
        document.body.classList.add('print-outline-only');
        var cleanup = function () { document.body.classList.remove('print-outline-only'); };
        window.addEventListener('afterprint', cleanup, {once: true});
        window.print();
        setTimeout(cleanup, 1000);
      },

      async generateQuiz() {
        var courseId = this.courseId();
        if (!courseId || !this.quizChapterId || this.quizState === 'loading') return;
        var count = Math.max(1, Math.min(10, Number(this.quizCount) || 5));
        this.quizCount = count;
        var request = ++this.quizRequest;
        var key = this.courseKey;
        var chapterId = Number(this.quizChapterId);
        this.quizState = 'loading';
        this.quizError = '';
        try {
          var data = await ZY.api.post('/api/review/quiz', {
            course_id: courseId,
            chapter_id: chapterId,
            count: count,
          });
          if (request !== this.quizRequest || key !== this.courseKey) return;
          this.questions = Array.isArray(data.questions) ? data.questions : [];
          this.resetQuiz();
          this.quizState = 'done';
        } catch (e) {
          if (request !== this.quizRequest) return;
          this.quizError = this.httpErrorHint(e.status, e.message);
          this.quizState = 'error';
        }
      },
    };
  };
})();
