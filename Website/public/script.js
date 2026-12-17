(() => {
  'use strict';

  const $ = (selector, scope = document) => scope.querySelector(selector);
  const $$ = (selector, scope = document) => Array.from(scope.querySelectorAll(selector));

  // Mobile navigation.
  const header = $('.site-header');
  const toggle = $('.nav-toggle');
  const nav = $('#site-nav');

  const closeNav = () => {
    if (!toggle || !nav) return;
    toggle.setAttribute('aria-expanded', 'false');
    header.classList.remove('nav-open');
  };

  if (toggle && nav) {
    toggle.addEventListener('click', () => {
      const open = toggle.getAttribute('aria-expanded') === 'true';
      toggle.setAttribute('aria-expanded', String(!open));
      header.classList.toggle('nav-open', !open);
    });
    $$('a', nav).forEach((link) => link.addEventListener('click', closeNav));
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') closeNav();
    });
    document.addEventListener('click', (event) => {
      if (header.classList.contains('nav-open') && !header.contains(event.target)) closeNav();
    });
  }

  // Subtle header shadow after scrolling.
  const onScroll = () => {
    if (header) header.classList.toggle('scrolled', window.scrollY > 12);
  };
  onScroll();
  window.addEventListener('scroll', onScroll, { passive: true });

  // Footer year.
  $$('[data-year]').forEach((el) => { el.textContent = String(new Date().getFullYear()); });

  // Download metadata from version.json.
  const formatSize = (meta) => {
    if (meta && Number.isFinite(meta.bytes)) {
      const mb = meta.bytes / (1024 * 1024);
      return `${mb.toFixed(1)} MB`;
    }
    if (meta && meta.megabytes) return `${meta.megabytes} MB`;
    return null;
  };

  fetch('/version.json', { cache: 'no-store' })
    .then((response) => (response.ok ? response.json() : null))
    .then((meta) => {
      if (!meta) return;
      const version = meta.version || null;
      const size = formatSize(meta);
      const sha = meta.sha256 || null;
      if (version) $$('[data-version]').forEach((el) => { el.textContent = version; });
      if (size) $$('[data-size]').forEach((el) => { el.textContent = size; });
      if (sha) $$('[data-sha]').forEach((el) => { el.textContent = sha; });
      if (meta.filename) $$('a[data-download]').forEach((a) => { a.setAttribute('download', meta.filename); });
    })
    .catch(() => { /* Keep the built-in fallback text. */ });

  // Copy checksum.
  const copyButton = $('[data-copy]');
  if (copyButton) {
    copyButton.addEventListener('click', async () => {
      const sha = ($('[data-sha]') && $('[data-sha]').textContent.trim()) || '';
      if (!sha) return;
      let copied = false;
      try {
        if (navigator.clipboard && window.isSecureContext) {
          await navigator.clipboard.writeText(sha);
          copied = true;
        }
      } catch (_) { copied = false; }
      if (!copied) {
        const area = document.createElement('textarea');
        area.value = sha;
        area.setAttribute('readonly', '');
        area.style.position = 'fixed';
        area.style.opacity = '0';
        document.body.appendChild(area);
        area.select();
        try { copied = document.execCommand('copy'); } catch (_) { copied = false; }
        area.remove();
      }
      copyButton.textContent = copied ? 'Copied' : 'Select';
      copyButton.classList.toggle('copied', copied);
      if (!copied) {
        const code = $('[data-sha]');
        if (code) {
          const range = document.createRange();
          range.selectNodeContents(code);
          const selection = window.getSelection();
          if (selection) { selection.removeAllRanges(); selection.addRange(range); }
        }
      }
      window.setTimeout(() => {
        copyButton.textContent = 'Copy';
        copyButton.classList.remove('copied');
      }, 1800);
    });
  }

  // Copy the VirusTotal SHA-256 hash.
  const vtCopy = $('[data-copy-vt]');
  if (vtCopy) {
    vtCopy.addEventListener('click', async () => {
      const hash = ($('[data-vt-hash]') && $('[data-vt-hash]').textContent.trim()) || '';
      if (!hash) return;
      let copied = false;
      try {
        if (navigator.clipboard && window.isSecureContext) {
          await navigator.clipboard.writeText(hash);
          copied = true;
        }
      } catch (_) { copied = false; }
      if (!copied) {
        const area = document.createElement('textarea');
        area.value = hash;
        area.setAttribute('readonly', '');
        area.style.position = 'fixed';
        area.style.opacity = '0';
        document.body.appendChild(area);
        area.select();
        try { copied = document.execCommand('copy'); } catch (_) { copied = false; }
        area.remove();
      }
      vtCopy.textContent = copied ? 'Copied' : 'Select';
      vtCopy.classList.toggle('copied', copied);
      if (!copied) {
        const code = $('[data-vt-hash]');
        if (code) {
          const range = document.createRange();
          range.selectNodeContents(code);
          const selection = window.getSelection();
          if (selection) { selection.removeAllRanges(); selection.addRange(range); }
        }
      }
      window.setTimeout(() => {
        vtCopy.textContent = 'Copy';
        vtCopy.classList.remove('copied');
      }, 1800);
    });
  }

  // Reveal on scroll. Content stays visible when motion is reduced or JS fails.
  const reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const revealItems = $$('.reveal');
  if (reduceMotion || !('IntersectionObserver' in window)) {
    revealItems.forEach((el) => el.classList.add('in'));
  } else {
    const observer = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add('in');
          observer.unobserve(entry.target);
        }
      });
    }, { rootMargin: '0px 0px -8% 0px', threshold: 0.08 });
    revealItems.forEach((el) => observer.observe(el));
  }
})();
