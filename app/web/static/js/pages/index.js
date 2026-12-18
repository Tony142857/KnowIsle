/* 知屿 KnowIsle v1.6 首页交互：
 * - homeFeed：动态流 GET /api/feed → {new_resources, hot_posts, hot_fallback}
 *   支持 7 天热门回落为「社区精选」语义标签；列表时间统一走 ZY.relTime。
 * - heroShowcase：产品交互展台切换（AI 溯源问答 / 考前智能自测 / 课程共建沉淀）、
 *   引用序号联动与交互式单选示例。
 * - 首屏入场交错编排通过 ZY.motion.hero() 在 DOMContentLoaded 后按需加载 GSAP。
 *
 * 加载时序：非 defer 同步脚本，早于 defer 的 Alpine 启动前完成组件注册。
 */
(function () {
  'use strict';

  document.addEventListener('alpine:init', function () {
    Alpine.data('homeFeed', function () {
      return {
        loading: true,
        error: '',
        newResources: [],
        hotPosts: [],
        hotFallback: false,
        rel(iso) {
          return window.ZY && ZY.relTime ? ZY.relTime(iso) : (iso || '').slice(0, 10);
        },
        async init() {
          this.loading = true;
          this.error = '';
          try {
            const data = await ZY.api.get('/api/feed');
            this.newResources = data.new_resources || [];
            this.hotPosts = data.hot_posts || [];
            this.hotFallback = Boolean(data.hot_fallback);
            this.$nextTick(() => {
              if (window.ZY && window.ZY.motion) window.ZY.motion.update(this.$el);
            });
          } catch (e) {
            this.error = e.message || '动态加载失败';
          } finally {
            this.loading = false;
          }
        },
      };
    });

    Alpine.data('heroShowcase', function () {
      return {
        tab: 'rag',
        selectedCite: 1,
        demoChoice: 'B',
        setTab(name) {
          if (this.tab === name) return;
          this.tab = name;
          this.$nextTick(() => {
            if (window.ZY && window.ZY.motion && window.ZY.motion.tabs && this.$refs && this.$refs.panel) {
              window.ZY.motion.tabs(this.$refs.panel);
            }
          });
        },
        focusCite(idx) {
          this.selectedCite = idx;
        },
        pickDemoQuiz(choice) {
          this.demoChoice = choice;
        },
        showcaseHref() {
          if (this.tab === 'quiz') return '/library/review';
          if (this.tab === 'co') return '/majors';
          return '/library';
        },
      };
    });
  });

  function startHeroMotion() {
    if (!window.ZY || !window.ZY.motion || !window.ZY.motion.hero) return;
    var stage = document.getElementById('hero-stage');
    if (stage) window.ZY.motion.hero(stage);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', startHeroMotion);
  } else {
    startHeroMotion();
  }
})();
