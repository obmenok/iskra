(function() {
  const root = document.documentElement;
  const savedTheme = localStorage.getItem('iskra-theme');
  if (savedTheme === 'dark') root.setAttribute('data-theme', 'dark');
  const savedSize = localStorage.getItem('iskra-font');
  if (savedSize) root.style.setProperty('--reader-font', savedSize + 'px');

  window.toggleTheme = function() {
    const next = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    root.setAttribute('data-theme', next);
    localStorage.setItem('iskra-theme', next);
  };
  window.changeFont = function(delta) {
    const cur = parseInt(getComputedStyle(root).getPropertyValue('--reader-font')) || 16;
    const next = Math.max(13, Math.min(24, cur + delta));
    root.style.setProperty('--reader-font', next + 'px');
    localStorage.setItem('iskra-font', String(next));
  };

  // Переключение полос выпуска
  const tabs = Array.from(document.querySelectorAll('.page-tab'));
  const panes = Array.from(document.querySelectorAll('.page-pane'));
  function activatePage(idx) {
    if (!tabs.length) return;
    idx = Math.max(0, Math.min(tabs.length - 1, idx));
    tabs.forEach((t, i) => t.classList.toggle('active', i === idx));
    panes.forEach((p, i) => p.classList.toggle('active', i === idx));
    if (history.replaceState) history.replaceState(null, '', '#p' + (idx + 1));
  }
  tabs.forEach((tab, idx) => tab.addEventListener('click', () => activatePage(idx)));
  if (tabs.length) {
    const m = location.hash.match(/^#p(\d+)$/);
    activatePage(m ? parseInt(m[1], 10) - 1 : 0);
  }

  // Клавиатурная навигация: <- / -> по полосам, Alt+<- / Alt+-> по выпускам
  document.addEventListener('keydown', (e) => {
    if (['INPUT', 'TEXTAREA'].includes(document.activeElement?.tagName)) return;
    if (e.altKey && e.key === 'ArrowLeft') {
      const prev = document.querySelector('a[data-nav="prev"]');
      if (prev) location.href = prev.href;
    } else if (e.altKey && e.key === 'ArrowRight') {
      const next = document.querySelector('a[data-nav="next"]');
      if (next) location.href = next.href;
    } else if (!e.altKey && tabs.length) {
      const cur = tabs.findIndex(t => t.classList.contains('active'));
      if (e.key === 'ArrowLeft' && cur > 0) activatePage(cur - 1);
      if (e.key === 'ArrowRight' && cur < tabs.length - 1) activatePage(cur + 1);
    }
  });

  // Зум, перетаскивание скана и двусторонняя связь «заметка на скане <-> текст»
  document.querySelectorAll('.page-pane').forEach((pane) => {
    const box = pane.querySelector('.viewer-box');
    const stage = box?.querySelector('.viewer-stage');
    const wrap = stage?.querySelector('.scan-wrap');
    const label = box?.querySelector('.zoom-label');
    if (!box || !stage || !wrap) return;

    let zoom = 100;
    function applyZoom(z) {
      zoom = Math.max(80, Math.min(350, z));
      wrap.style.width = zoom + '%';
      if (label) label.textContent = zoom + '%';
    }
    box.querySelector('[data-zoom="in"]')?.addEventListener('click', () => applyZoom(zoom + 30));
    box.querySelector('[data-zoom="out"]')?.addEventListener('click', () => applyZoom(zoom - 30));
    box.querySelector('[data-zoom="fit"]')?.addEventListener('click', () => applyZoom(100));

    const toggleZonesBtn = box.querySelector('[data-toggle-zones]');
    toggleZonesBtn?.addEventListener('click', () => {
      const hidden = box.classList.toggle('zones-hidden');
      toggleZonesBtn.textContent = hidden ? 'Рамки: Выкл' : 'Рамки: Вкл';
    });

    stage.addEventListener('wheel', (e) => {
      if (e.ctrlKey) {
        e.preventDefault();
        applyZoom(zoom + (e.deltaY < 0 ? 25 : -25));
      }
    }, { passive: false });

    let dragging = false, moved = 0, sx = 0, sy = 0, sl = 0, st = 0;
    stage.addEventListener('mousedown', (e) => {
      dragging = true; moved = 0; stage.classList.add('dragging');
      sx = e.pageX; sy = e.pageY; sl = stage.scrollLeft; st = stage.scrollTop;
    });
    window.addEventListener('mouseup', () => { dragging = false; stage.classList.remove('dragging'); });
    stage.addEventListener('mousemove', (e) => {
      if (!dragging) return;
      const dx = e.pageX - sx, dy = e.pageY - sy;
      moved = Math.max(moved, Math.hypot(dx, dy));
      if (moved > 4) {
        e.preventDefault();
        stage.scrollLeft = sl - dx;
        stage.scrollTop = st - dy;
      }
    });

    function selectArticle(artId, scrollMode) {
      pane.querySelectorAll('.scan-zone.active').forEach(el => el.classList.remove('active'));
      pane.querySelectorAll('.article-item.active').forEach(el => el.classList.remove('active'));
      const zones = pane.querySelectorAll(`.scan-zone[data-art="${artId}"]`);
      const art = pane.querySelector(`#${artId}`);
      zones.forEach(z => z.classList.add('active'));
      if (art) {
        art.classList.add('active');
        if (scrollMode === 'text') {
          art.scrollIntoView({ behavior: 'smooth', block: 'center' });
        }
      }
      if (scrollMode === 'scan' && zones.length) {
        const z = zones[0];
        const zr = z.getBoundingClientRect();
        const sr = stage.getBoundingClientRect();
        const targetTop = stage.scrollTop + (zr.top - sr.top) - stage.clientHeight * 0.25;
        const targetLeft = stage.scrollLeft + (zr.left - sr.left) - stage.clientWidth * 0.2;
        stage.scrollTo({ top: Math.max(0, targetTop), left: Math.max(0, targetLeft), behavior: 'smooth' });
      }
    }

    // Наведение и клик по заметке прямо на скане
    pane.querySelectorAll('.scan-zone').forEach((zone) => {
      const artId = zone.dataset.art;
      zone.addEventListener('mouseenter', () => {
        pane.querySelectorAll(`.scan-zone[data-art="${artId}"]`).forEach(z => z.classList.add('hovered'));
      });
      zone.addEventListener('mouseleave', () => {
        pane.querySelectorAll(`.scan-zone[data-art="${artId}"]`).forEach(z => z.classList.remove('hovered'));
      });
      zone.addEventListener('click', (e) => {
        if (moved > 6) return;
        e.stopPropagation();
        selectArticle(artId, 'text');
      });
    });

    // Клик по кнопке «На скане» в тексте -> перелёт к заметке на скане
    pane.querySelectorAll('.btn-locate').forEach((btn) => {
      btn.addEventListener('click', () => selectArticle(btn.dataset.art, 'scan'));
    });
  });

  // Скрытая кнопка «Править» для администратора (показывается только если в браузере сохранён токен)
  if (localStorage.getItem('iskra_gh_token')) {
    const m = location.pathname.match(/\/(\d{4})\/([^\/]+)\/(?:index\.html)?$/);
    const nav = document.querySelector('.nav-links');
    if (m && nav) {
      const a = document.createElement('a');
      a.className = 'btn-tool';
      a.textContent = '✎ Править';
      a.style.textDecoration = 'none';
      const curHash = (location.hash || '#p1').replace('#p', '');
      a.href = '../../admin.html#' + m[1] + '/' + m[2] + '/' + (curHash || '1');
      a.addEventListener('click', () => {
        const idx = Array.from(document.querySelectorAll('.page-tab')).findIndex(t => t.classList.contains('active'));
        a.href = '../../admin.html#' + m[1] + '/' + m[2] + '/' + (idx >= 0 ? idx + 1 : 1);
      });
      nav.prepend(a);
    }
  }
})();
