/* 知屿 KnowIsle v1.5 登录页交互：
 * 流程（§3.1 邮箱降级通道）：
 *   1) 学号 + 校园邮箱发送验证码 → 2) 验证码校验登录 → 3) 首次登录补全资料建档。
 *
 * 加载时序：以非 defer 方式随 head 同步执行，早于 defer 的 Alpine 启动前经 alpine:init 注册。
 */
(function () {
  'use strict';

  var RESEND_COOLDOWN = 60; // 与服务端 EMAIL_CODE_COOLDOWN_SECONDS 默认一致

  document.addEventListener('alpine:init', function () {
    Alpine.data('loginForm', function () {
      return {
        step: 1,
        loading: false,
        error: '',
        hint: '',
        cooldown: 0,
        _timer: null,
        student_no: '',
        email: '',
        code: '',
        real_name: '',
        nickname: '',
        grade: '',
        major_id: '',
        majors: [],
        next: (function () {
          var value = new URLSearchParams(window.location.search).get('next') || '/';
          return value.startsWith('/') && !value.startsWith('//') && !value.includes('\\') ? value : '/';
        })(),

        init() {
          var self = this;
          ['student_no', 'email', 'real_name', 'nickname', 'grade', 'major_id'].forEach(function (key) {
            self.$watch(key, function () { self.saveDraft(); });
          });
          this.$watch('student_no', function () { self.restoreDraft(); });
        },

        draftKey() {
          return 'login:' + this.student_no.trim();
        },

        saveDraft() {
          if (!this.student_no.trim()) return;
          if (window.ZY && ZY.drafts) {
            ZY.drafts.save(this.draftKey(), {
              email: this.email,
              real_name: this.real_name,
              nickname: this.nickname,
              grade: this.grade,
              major_id: this.major_id,
            }, 'anonymous');
          }
        },

        restoreDraft() {
          if (!window.ZY || !ZY.drafts) return;
          var draft = ZY.drafts.load(this.draftKey(), 'anonymous');
          if (!draft) return;
          var keys = ['email', 'real_name', 'nickname', 'grade', 'major_id'];
          for (var i = 0; i < keys.length; i++) {
            var key = keys[i];
            if (draft[key] !== undefined) this[key] = draft[key];
          }
        },

        focusStep() {
          this.$nextTick(function () {
            var id = this.step === 1 ? 'login-student-no' : (this.step === 2 ? 'login-code' : 'login-real-name');
            var el = document.getElementById(id);
            if (el) el.focus();
          }.bind(this));
        },

        _startCooldown() {
          var self = this;
          this.cooldown = RESEND_COOLDOWN;
          if (this._timer) clearInterval(this._timer);
          this._timer = setInterval(function () {
            self.cooldown -= 1;
            if (self.cooldown <= 0) {
              clearInterval(self._timer);
              self._timer = null;
              self.cooldown = 0;
            }
          }, 1000);
        },

        async _post(url, body) {
          this.loading = true;
          this.error = '';
          this.hint = '';
          if (window.ZY && ZY.setBusy) ZY.setBusy(this, true);
          try {
            return await ZY.api.post(url, body);
          } finally {
            this.loading = false;
            if (window.ZY && ZY.setBusy) ZY.setBusy(this, false);
          }
        },

        async sendCode() {
          if (this.loading || this.cooldown > 0) return;
          if (!this.student_no || !this.email) {
            this.error = '请填写学号与校园邮箱';
            return;
          }
          this.saveDraft();
          try {
            var data = await this._post('/api/auth/email/code', {
              student_no: this.student_no,
              email: this.email,
            });
            this.step = Math.max(this.step, 2);
            this.focusStep();
            this._startCooldown();
            this.hint = data.dev_code
              ? ('开发模式验证码：' + data.dev_code + '（10 分钟内有效）')
              : '验证码已发送到邮箱，10 分钟内有效';
          } catch (e) {
            this.error = e.message;
          }
        },

        async verify() {
          if (this.loading) return;
          var body = {student_no: this.student_no, email: this.email, code: this.code};
          if (this.step === 3) {
            Object.assign(body, {
              real_name: this.real_name,
              nickname: this.nickname,
              grade: this.grade || null,
              major_id: this.major_id ? Number(this.major_id) : null,
            });
          }
          try {
            var data = await this._post('/api/auth/email/verify', body);
            if (data.need_profile) {
              this.step = 3;
              this.hint = '该学号首次登录，请补全资料完成建档';
              if (!this.majors.length) {
                var mj = await ZY.api.get('/api/majors');
                this.majors = mj.items || [];
              }
              this.focusStep();
              return;
            }
            if (window.ZY && ZY.drafts) ZY.drafts.remove(this.draftKey(), 'anonymous');
            window.location.href = this.next;
          } catch (e) {
            this.error = e.message || '登录失败，请检查输入后重试';
          }
        },

        reset() {
          this.step = 1;
          this.code = '';
          this.error = '';
          this.hint = '';
          this.focusStep();
        },
      };
    });
  });

  function startLoginMotion() {
    if (!window.ZY || !window.ZY.motion || !window.ZY.motion.hero) return;
    var stage = document.getElementById('login-stage');
    if (stage) window.ZY.motion.hero(stage);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', startLoginMotion);
  } else {
    startLoginMotion();
  }
})();
