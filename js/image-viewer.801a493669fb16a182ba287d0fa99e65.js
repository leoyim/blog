(function () {
  'use strict';

  var ICON_CLOSE =
    '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>';
  var ICON_PREV =
    '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 5l-7 7 7 7"/></svg>';
  var ICON_NEXT =
    '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 5l7 7-7 7"/></svg>';

  var content = null;
  var viewer = null;
  var stage = null;
  var imageEl = null;
  var counterEl = null;
  var thumbsEl = null;
  var closeBtn = null;

  var items = [];
  var current = 0;
  var isOpen = false;
  var loadToken = 0;
  var lastFocused = null;
  var preloaded = {};
  var touchStartX = 0;
  var touchStartY = 0;
  var touching = false;

  function resolveImageUrl(img) {
    return (
      img.getAttribute('data-src') ||
      img.currentSrc ||
      img.getAttribute('src') ||
      ''
    );
  }

  function isGalleryImage(img) {
    if (!img || !img.tagName || img.tagName.toLowerCase() !== 'img') {
      return false;
    }
    if (img.classList.contains('emoji')) {
      return false;
    }
    if (img.closest('pre, code, .image-viewer')) {
      return false;
    }
    var url = resolveImageUrl(img);
    if (!url) {
      return false;
    }
    if (!img.getAttribute('data-src') && /loading\.svg/i.test(url)) {
      return false;
    }
    return true;
  }

  function collectImages() {
    if (!content) {
      return [];
    }
    var imgs = content.querySelectorAll('img');
    var list = [];
    for (var i = 0; i < imgs.length; i++) {
      if (isGalleryImage(imgs[i])) {
        list.push(imgs[i]);
      }
    }
    return list;
  }

  function buildViewer() {
    viewer = document.createElement('div');
    viewer.className = 'image-viewer';
    viewer.id = 'image-viewer';
    viewer.setAttribute('role', 'dialog');
    viewer.setAttribute('aria-modal', 'true');
    viewer.setAttribute('aria-label', '图片查看器');
    viewer.setAttribute('aria-hidden', 'true');
    viewer.setAttribute('tabindex', '-1');
    viewer.innerHTML =
      '<div class="image-viewer__topbar">' +
        '<div class="image-viewer__counter" aria-live="polite"></div>' +
        '<button type="button" class="image-viewer__close" aria-label="关闭图片查看器">' +
          ICON_CLOSE +
        '</button>' +
      '</div>' +
      '<div class="image-viewer__stage">' +
        '<button type="button" class="image-viewer__nav image-viewer__nav--prev" aria-label="上一张">' +
          ICON_PREV +
        '</button>' +
        '<img class="image-viewer__image" alt="" draggable="false">' +
        '<div class="image-viewer__spinner" aria-hidden="true"></div>' +
        '<button type="button" class="image-viewer__nav image-viewer__nav--next" aria-label="下一张">' +
          ICON_NEXT +
        '</button>' +
      '</div>' +
      '<div class="image-viewer__thumbs" aria-label="图片缩略图"></div>';
    document.body.appendChild(viewer);

    stage = viewer.querySelector('.image-viewer__stage');
    imageEl = viewer.querySelector('.image-viewer__image');
    counterEl = viewer.querySelector('.image-viewer__counter');
    thumbsEl = viewer.querySelector('.image-viewer__thumbs');
    closeBtn = viewer.querySelector('.image-viewer__close');

    closeBtn.addEventListener('click', close);
    viewer
      .querySelector('.image-viewer__nav--prev')
      .addEventListener('click', function (e) {
        e.stopPropagation();
        prev();
      });
    viewer
      .querySelector('.image-viewer__nav--next')
      .addEventListener('click', function (e) {
        e.stopPropagation();
        next();
      });

    viewer.addEventListener('click', function (e) {
      if (e.target === viewer || e.target === stage) {
        close();
      }
    });

    thumbsEl.addEventListener('click', function (e) {
      var btn = e.target.closest ? e.target.closest('.image-viewer__thumb') : null;
      if (!btn) {
        return;
      }
      var idx = parseInt(btn.getAttribute('data-index'), 10);
      if (!isNaN(idx)) {
        show(idx, idx > current ? 1 : -1);
      }
    });

    stage.addEventListener(
      'touchstart',
      function (e) {
        if (e.touches.length !== 1) {
          touching = false;
          return;
        }
        touching = true;
        touchStartX = e.touches[0].clientX;
        touchStartY = e.touches[0].clientY;
      },
      { passive: true }
    );

    stage.addEventListener(
      'touchend',
      function (e) {
        if (!touching) {
          return;
        }
        touching = false;
        var t = e.changedTouches[0];
        var dx = t.clientX - touchStartX;
        var dy = t.clientY - touchStartY;
        if (Math.abs(dx) > 45 && Math.abs(dx) > Math.abs(dy) * 1.2) {
          if (dx < 0) {
            next();
          } else {
            prev();
          }
        }
      },
      { passive: true }
    );

    imageEl.addEventListener('dragstart', function (e) {
      e.preventDefault();
    });
  }

  function renderThumbs() {
    thumbsEl.innerHTML = '';
    items.forEach(function (img, idx) {
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'image-viewer__thumb';
      btn.setAttribute('data-index', idx);
      btn.setAttribute('aria-label', '查看第 ' + (idx + 1) + ' 张图片');
      btn.title = img.alt || '第 ' + (idx + 1) + ' 张图片';

      var thumb = document.createElement('img');
      thumb.alt = '';
      thumb.loading = 'lazy';
      thumb.decoding = 'async';
      thumb.src = resolveImageUrl(img);
      btn.appendChild(thumb);
      thumbsEl.appendChild(btn);
    });
  }

  function centerThumb(btn) {
    var target = btn.offsetLeft - (thumbsEl.clientWidth - btn.offsetWidth) / 2;
    if (target < 0) {
      target = 0;
    }
    var maxScroll = thumbsEl.scrollWidth - thumbsEl.clientWidth;
    if (target > maxScroll) {
      target = maxScroll;
    }
    if (Math.abs(thumbsEl.scrollLeft - target) > 1) {
      if (typeof thumbsEl.scrollTo === 'function') {
        thumbsEl.scrollTo({ left: target, behavior: 'smooth' });
      } else {
        thumbsEl.scrollLeft = target;
      }
    }
  }

  function updateUI() {
    var total = items.length;
    counterEl.textContent = current + 1 + ' / ' + total;
    viewer.classList.toggle('is-single', total <= 1);

    var btns = thumbsEl.children;
    for (var i = 0; i < btns.length; i++) {
      var active = i === current;
      btns[i].classList.toggle('is-active', active);
      if (active) {
        btns[i].setAttribute('aria-current', 'true');
      } else {
        btns[i].removeAttribute('aria-current');
      }
    }
    if (btns[current]) {
      centerThumb(btns[current]);
    }
  }

  function preload(index) {
    var total = items.length;
    if (total < 2) {
      return;
    }
    var idx = ((index % total) + total) % total;
    var url = resolveImageUrl(items[idx]);
    if (!url || preloaded[url]) {
      return;
    }
    preloaded[url] = true;
    var im = new Image();
    im.src = url;
  }

  function show(index, direction) {
    var total = items.length;
    if (!total) {
      return;
    }
    current = ((index % total) + total) % total;
    var source = items[current];
    var url = resolveImageUrl(source);
    var token = ++loadToken;

    viewer.style.setProperty(
      '--iv-dir',
      typeof direction === 'number' ? String(direction) : '0'
    );
    updateUI();
    imageEl.classList.remove('is-loaded');
    viewer.classList.add('is-loading');
    imageEl.alt = source.alt || source.getAttribute('alt') || '';

    var preloader = new Image();
    var finish = function () {
      if (token !== loadToken) {
        return;
      }
      imageEl.src = url;
      viewer.classList.remove('is-loading');
      imageEl.classList.add('is-loaded');
    };
    preloader.onload = finish;
    preloader.onerror = finish;
    preloader.src = url;

    // 图片已在浏览器缓存中时，确保能及时结束加载态
    if (preloader.complete && preloader.naturalWidth > 0) {
      finish();
    }

    preload(current + 1);
    preload(current - 1);
  }

  function prev() {
    show(current - 1, -1);
  }

  function next() {
    show(current + 1, 1);
  }

  function onKeydown(e) {
    if (!isOpen) {
      return;
    }
    if (e.key === 'Escape' || e.key === 'Esc') {
      e.preventDefault();
      close();
      return;
    }
    if (e.key === 'ArrowLeft') {
      e.preventDefault();
      prev();
      return;
    }
    if (e.key === 'ArrowRight') {
      e.preventDefault();
      next();
      return;
    }
    if (e.key === 'Tab') {
      var focusables = viewer.querySelectorAll('button');
      var list = [];
      for (var i = 0; i < focusables.length; i++) {
        if (focusables[i].offsetParent !== null) {
          list.push(focusables[i]);
        }
      }
      if (!list.length) {
        return;
      }
      var first = list[0];
      var last = list[list.length - 1];
      var pos = list.indexOf(document.activeElement);
      if (e.shiftKey) {
        if (pos <= 0) {
          e.preventDefault();
          last.focus();
        }
      } else if (pos === -1 || pos === list.length - 1) {
        e.preventDefault();
        first.focus();
      }
    }
  }

  function open(index) {
    lastFocused = document.activeElement;
    items = collectImages();
    if (!items.length) {
      return;
    }
    if (!viewer) {
      buildViewer();
    }
    renderThumbs();
    isOpen = true;
    viewer.classList.add('is-open');
    viewer.setAttribute('aria-hidden', 'false');
    document.documentElement.classList.add('image-viewer-open');
    document.addEventListener('keydown', onKeydown, true);
    show(index, 0);
    viewer.focus({ preventScroll: true });
  }

  function close() {
    if (!isOpen) {
      return;
    }
    isOpen = false;
    loadToken++;
    viewer.classList.remove('is-open', 'is-loading');
    viewer.setAttribute('aria-hidden', 'true');
    document.documentElement.classList.remove('image-viewer-open');
    document.removeEventListener('keydown', onKeydown, true);
    if (
      lastFocused &&
      lastFocused !== document.body &&
      typeof lastFocused.focus === 'function' &&
      document.contains(lastFocused)
    ) {
      lastFocused.focus({ preventScroll: true });
    }
    lastFocused = null;
  }

  function bindContent() {
    content = document.querySelector('article.single .content');
    if (!content) {
      return;
    }
    // 使用捕获阶段，先于主题内置 lightGallery 的点击处理，避免重复弹层
    content.addEventListener(
      'click',
      function (e) {
        if (
          e.button !== 0 ||
          e.metaKey ||
          e.ctrlKey ||
          e.shiftKey ||
          e.altKey
        ) {
          return;
        }
        var img =
          e.target && e.target.closest ? e.target.closest('img') : null;
        if (!img || !content.contains(img) || !isGalleryImage(img)) {
          return;
        }
        var list = collectImages();
        var idx = list.indexOf(img);
        if (idx < 0) {
          return;
        }
        e.preventDefault();
        e.stopPropagation();
        if (e.stopImmediatePropagation) {
          e.stopImmediatePropagation();
        }
        open(idx);
      },
      true
    );
  }

  function init() {
    if (content) {
      return;
    }
    bindContent();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
