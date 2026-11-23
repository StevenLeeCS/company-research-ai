/* Progressive enhancement: the HTML remains the complete report. */
(() => {
  const brands = Array.from(document.querySelectorAll('details.brand'));
  function revealTarget(hash = location.hash) {
    let id;
    try { id = decodeURIComponent(hash.slice(1)); } catch { return; }
    const target = document.getElementById(id);
    if (!target) return;
    for (let node = target; node; node = node.parentElement) {
      if (node.tagName === 'DETAILS') node.open = true;
    }
    target.scrollIntoView();
  }
  function syncBrands() {
    document.querySelectorAll('.brand-index a').forEach(link => {
      const brand = document.getElementById(link.getAttribute('aria-controls'));
      if (brand) link.setAttribute('aria-expanded', String(brand.open));
    });
  }
  brands.forEach(brand => brand.addEventListener('toggle', syncBrands));
  syncBrands();

  document.addEventListener('click', event => {
    if (!(event.target instanceof Element)) return;
    const all = event.target.closest('[data-brands]');
    if (all) {
      const open = all.dataset.brands === 'open';
      brands.forEach(brand => brand.open = open);
      document.querySelectorAll('#business .more-products').forEach(extra => extra.open = open);
    }
    const collapse = event.target.closest('[data-collapse-products]');
    if (collapse) {
      const extra = collapse.closest('.more-products');
      extra.open = false;
      extra.querySelector('summary').focus({preventScroll: true});
      extra.querySelector('summary').scrollIntoView({block: 'nearest'});
    }
    const link = event.target.closest('a');
    if (link && (link.getAttribute('href') || '').startsWith('#')) {
      setTimeout(() => revealTarget(link.hash), 0);
    }
  });
  window.addEventListener('hashchange', () => revealTarget());

  const nav = document.querySelector('.section-nav');
  const navLinks = Array.from(nav.querySelectorAll('.nav-inner>a[href^="#"]'));
  const brandLinks = Array.from(nav.querySelectorAll('.toc-brand-links>a'));
  const chapters = navLinks.map(link => document.getElementById(link.hash.slice(1)));
  function updateNav() {
    const offset = innerWidth <= 760 ? nav.getBoundingClientRect().bottom + 26 : 45;
    let current = 0;
    chapters.forEach((chapter, index) => {
      if (chapter && chapter.getBoundingClientRect().top <= offset) current = index;
    });
    if (scrollY > 0 && scrollY + innerHeight >= document.documentElement.scrollHeight - 2) {
      current = navLinks.length - 1;
    }
    navLinks.forEach((link, index) => {
      if (index === current) link.setAttribute('aria-current', 'location');
      else link.removeAttribute('aria-current');
    });
    let currentBrand = null;
    if (chapters[current]?.id === 'business') brands.forEach(brand => {
      if (brand.getBoundingClientRect().top <= offset) currentBrand = brand.id;
    });
    brandLinks.forEach(link => {
      if (link.hash === '#' + currentBrand) link.setAttribute('aria-current', 'location');
      else link.removeAttribute('aria-current');
    });
  }
  let navFrame = 0;
  function queueNav() {
    if (navFrame) return;
    navFrame = requestAnimationFrame(() => { navFrame = 0; updateNav(); });
  }
  window.addEventListener('scroll', queueNav, {passive: true});
  window.addEventListener('resize', queueNav);
  document.addEventListener('toggle', queueNav, true);

  let printState = [];
  window.addEventListener('beforeprint', () => {
    printState = Array.from(document.querySelectorAll('details')).map(el => [el, el.open]);
    printState.forEach(([el]) => el.open = true);
  });
  window.addEventListener('afterprint', () => printState.forEach(([el, open]) => el.open = open));
  if (location.hash) revealTarget();
  updateNav();
})();
