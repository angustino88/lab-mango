/* Lab Mango Django Admin enhancements for Expiring Banners and One-time Alerts.
   - Live banner / toast preview synced with form inputs (textContent only, no innerHTML)
   - Visual tone pill selector synced with the underlying <select>
   - Live character counters for message & details
   - Safe POST submission helper for inline changelist row actions (avoids nested <form>) */
(function () {
  'use strict';

  const TONE_ICONS = {
    info: 'i',
    warning: '!',
    error: '×',
    success: '✓',
    announcement: '★',
  };

  function enhanceCharCounter(input) {
    if (!input || input.dataset.lmCounterEnhanced === 'true') return;
    input.dataset.lmCounterEnhanced = 'true';
    const maxLen = Number(input.getAttribute('maxlength') || 255);

    const stack = document.createElement('div');
    stack.className = 'lm-field-stack';
    const counter = document.createElement('span');
    counter.className = 'lm-char-counter';

    input.insertAdjacentElement('beforebegin', stack);
    stack.appendChild(input);
    stack.appendChild(counter);

    function render() {
      const len = input.value.length;
      counter.textContent = `${len} / ${maxLen}`;
      counter.classList.toggle('is-near-limit', len >= Math.floor(maxLen * 0.85) && len < maxLen);
      counter.classList.toggle('is-at-limit', len >= maxLen);
    }

    input.addEventListener('input', render);
    render();
  }

  function enhanceTonePicker(select) {
    if (!select || select.dataset.lmToneEnhanced === 'true') return;
    select.dataset.lmToneEnhanced = 'true';

    const container = document.createElement('div');
    container.className = 'lm-tone-picker';
    container.setAttribute('role', 'radiogroup');
    container.setAttribute('aria-label', 'Notification tone');

    const buttons = [];
    Array.from(select.options).forEach((opt) => {
      if (!opt.value) return;
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'lm-tone-option';
      btn.dataset.tone = opt.value;
      btn.setAttribute('role', 'radio');

      const dot = document.createElement('span');
      dot.className = 'lm-tone-option__dot';
      dot.setAttribute('aria-hidden', 'true');

      const label = document.createElement('span');
      label.textContent = opt.textContent || opt.value;

      btn.appendChild(dot);
      btn.appendChild(label);

      btn.addEventListener('click', () => {
        select.value = opt.value;
        select.dispatchEvent(new Event('change', { bubbles: true }));
      });

      container.appendChild(btn);
      buttons.push({ value: opt.value, btn });
    });

    function sync() {
      buttons.forEach(({ value, btn }) => {
        const selected = select.value === value;
        btn.classList.toggle('is-selected', selected);
        btn.setAttribute('aria-checked', selected ? 'true' : 'false');
      });
    }

    select.classList.add('lm-tone-select-hidden');
    select.setAttribute('tabindex', '-1');
    select.insertAdjacentElement('afterend', container);
    select.addEventListener('change', sync);
    sync();
  }

  function initLivePreview() {
    const previewRoot = document.querySelector('[data-lm-notif-preview]');
    if (!previewRoot) return;

    const mode = previewRoot.dataset.mode || 'banner';
    const messageInput = document.getElementById('id_message');
    const detailsInput = document.getElementById('id_details');
    const toneSelect = document.getElementById('id_message_type');
    const dismissCheckbox = document.getElementById('id_is_dismissible');
    const targetSelect = document.getElementById('id_target_user');

    const surface = previewRoot.querySelector('[data-lm-preview-surface]');
    const iconEl = previewRoot.querySelector('[data-lm-preview-icon]');
    const titleEl = previewRoot.querySelector('[data-lm-preview-title]');
    const detailsEl = previewRoot.querySelector('[data-lm-preview-details]');
    const metaEl = previewRoot.querySelector('[data-lm-preview-meta]');

    let scheduleSummary = mode === 'alert' ? 'Default (7 days in bell)' : 'Schedule below';

    function getAudienceLabel() {
      if (!targetSelect) return 'All users';
      const selected = targetSelect.options[targetSelect.selectedIndex];
      if (!selected || !selected.value) return 'All users (broadcast)';
      return `User: ${(selected.textContent || '').trim()}`;
    }

    function render() {
      const tone = (toneSelect && toneSelect.value) || 'info';
      const msg = (messageInput && messageInput.value.trim()) || '';
      const details = (detailsInput && detailsInput.value.trim()) || '';

      if (surface) {
        surface.dataset.tone = tone;
        if (mode === 'banner' && dismissCheckbox) {
          surface.dataset.dismissible = dismissCheckbox.checked ? 'true' : 'false';
        }
      }
      if (iconEl) {
        iconEl.textContent = TONE_ICONS[tone] || 'i';
      }
      if (titleEl) {
        titleEl.textContent =
          msg || (mode === 'banner' ? 'Your banner headline appears here' : 'Your one-time alert headline appears here');
      }
      if (detailsEl) {
        detailsEl.textContent = details;
      }
      if (metaEl) {
        metaEl.textContent = `${getAudienceLabel()} · ${scheduleSummary}`;
      }
    }

    if (messageInput) {
      enhanceCharCounter(messageInput);
      messageInput.addEventListener('input', render);
    }
    if (detailsInput) {
      enhanceCharCounter(detailsInput);
      detailsInput.addEventListener('input', render);
    }
    if (toneSelect) {
      enhanceTonePicker(toneSelect);
      toneSelect.addEventListener('change', render);
    }
    if (dismissCheckbox) {
      dismissCheckbox.addEventListener('change', render);
    }
    if (targetSelect) {
      targetSelect.addEventListener('change', render);
      // Django's Select2 autocomplete emits jQuery change events; observe selection text updates too.
      if (window.django && window.django.jQuery) {
        window.django.jQuery(targetSelect).on('change select2:select select2:clear', render);
      }
    }

    document.addEventListener('lm:dtp-change', (ev) => {
      if (ev.detail && ev.detail.summary) {
        scheduleSummary = ev.detail.summary;
        render();
      }
    });

    render();
  }

  function initPostButtons() {
    const standaloneForm = document.getElementById('lm-row-action-form');

    document.addEventListener('click', (ev) => {
      const btn = ev.target.closest('[data-lm-post-url]');
      if (!btn) return;
      const confirmMsg = btn.dataset.lmConfirm;
      if (confirmMsg && !window.confirm(confirmMsg)) {
        ev.preventDefault();
        return;
      }
      if (!standaloneForm) return;
      ev.preventDefault();
      standaloneForm.action = btn.dataset.lmPostUrl;
      standaloneForm.submit();
    });

    document.addEventListener('submit', (ev) => {
      const form = ev.target;
      if (!(form instanceof HTMLFormElement)) return;
      const confirmMsg = form.dataset.lmConfirm;
      if (confirmMsg && !window.confirm(confirmMsg)) {
        ev.preventDefault();
      }
    });
  }

  function init() {
    initLivePreview();
    initPostButtons();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
