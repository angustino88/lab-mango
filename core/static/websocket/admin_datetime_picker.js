/* Lab Mango Django Admin quick-pick date & 24-hour time widget.
   Zero external dependencies; formats presets in Django's configured TIME_ZONE.
   Progressively enhances the native <input type="time"> into a clean 24h HH:MM input
   with ±15m nudges and a fast Hour (00–23) + Minute (00–55 & ±1m) grid popover. */
(function () {
  'use strict';

  const QUICK_TIMES = ['09:00', '12:00', '17:00', '18:00', '23:59'];
  const MINUTE_STEPS = [0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55];

  function pad2(n) {
    return String(n).padStart(2, '0');
  }

  function formatPartsInTz(date, timeZone) {
    const formatter = new Intl.DateTimeFormat('en-CA', {
      timeZone: timeZone,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23',
    });
    const parts = {};
    for (const part of formatter.formatToParts(date)) {
      parts[part.type] = part.value;
    }
    return {
      dateStr: `${parts.year}-${parts.month}-${parts.day}`,
      timeStr: `${parts.hour}:${parts.minute}`,
      hour: Number(parts.hour),
      minute: Number(parts.minute),
    };
  }

  function formatDisplayDate(dateStr, timeStr) {
    const [year, month, day] = dateStr.split('-').map(Number);
    const [hour, minute] = timeStr.split(':').map(Number);
    if (!year || !month || !day || Number.isNaN(hour) || Number.isNaN(minute)) return '';
    const ref = new Date(Date.UTC(year, month - 1, day, 12, 0));
    const weekdayMonthDay = new Intl.DateTimeFormat('en-US', {
      timeZone: 'UTC',
      weekday: 'short',
      month: 'short',
      day: 'numeric',
      year: 'numeric',
    }).format(ref);
    return `${weekdayMonthDay} at ${pad2(hour)}:${pad2(minute)}`;
  }

  function diffMinutesFromNowInTz(dateStr, timeStr, timeZone) {
    const nowParts = formatPartsInTz(new Date(), timeZone);
    const [ny, nm, nd] = nowParts.dateStr.split('-').map(Number);
    const [sy, sm, sd] = dateStr.split('-').map(Number);
    const [sh, smin] = timeStr.split(':').map(Number);
    const nowUtcWall = Date.UTC(ny, nm - 1, nd, nowParts.hour, nowParts.minute);
    const selUtcWall = Date.UTC(sy, sm - 1, sd, sh, smin);
    return Math.round((selUtcWall - nowUtcWall) / 60000);
  }

  function formatDuration(minutes) {
    if (minutes < 60) return `${minutes} min`;
    const hours = Math.floor(minutes / 60);
    const remMin = minutes % 60;
    if (hours < 24) {
      return remMin >= 10 ? `${hours}h ${remMin}m` : `${hours} ${hours === 1 ? 'hour' : 'hours'}`;
    }
    const days = Math.floor(hours / 24);
    const remHours = hours % 24;
    if (remHours >= 2) return `${days}d ${remHours}h`;
    return `${days} ${days === 1 ? 'day' : 'days'}`;
  }

  function parseUserTime(raw) {
    const cleaned = (raw || '').trim();
    if (!cleaned) return '';
    // Accept "14:30", "9:5", "1430", "930", "18"
    let h = NaN;
    let m = NaN;
    if (cleaned.includes(':')) {
      const [hPart, mPart] = cleaned.split(':');
      h = Number(hPart);
      m = mPart === '' ? 0 : Number(mPart);
    } else if (/^\d{1,2}$/.test(cleaned)) {
      h = Number(cleaned);
      m = 0;
    } else if (/^\d{3,4}$/.test(cleaned)) {
      const padded = cleaned.padStart(4, '0');
      h = Number(padded.slice(0, 2));
      m = Number(padded.slice(2, 4));
    }
    if (Number.isInteger(h) && Number.isInteger(m) && h >= 0 && h <= 23 && m >= 0 && m <= 59) {
      return `${pad2(h)}:${pad2(m)}`;
    }
    return null;
  }

  function addMinutesToWallDateTime(dateStr, timeStr, deltaMinutes) {
    const [y, mo, d] = dateStr.split('-').map(Number);
    const [h, mi] = timeStr.split(':').map(Number);
    const dt = new Date(Date.UTC(y, mo - 1, d, h, mi + deltaMinutes));
    return {
      dateStr: `${dt.getUTCFullYear()}-${pad2(dt.getUTCMonth() + 1)}-${pad2(dt.getUTCDate())}`,
      timeStr: `${pad2(dt.getUTCHours())}:${pad2(dt.getUTCMinutes())}`,
    };
  }

  function buildClockIconSvg() {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('width', '15');
    svg.setAttribute('height', '15');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '2');
    svg.setAttribute('stroke-linecap', 'round');
    svg.setAttribute('stroke-linejoin', 'round');
    svg.setAttribute('aria-hidden', 'true');

    const circle = document.createElementNS(ns, 'circle');
    circle.setAttribute('cx', '12');
    circle.setAttribute('cy', '12');
    circle.setAttribute('r', '9');
    const poly = document.createElementNS(ns, 'polyline');
    poly.setAttribute('points', '12 7 12 12 15.5 14');
    svg.appendChild(circle);
    svg.appendChild(poly);
    return svg;
  }

  function enhanceTimePicker(root, dateInput, timeInput, timeZone, onExternalChange) {
    const timeWrap = root.querySelector('[data-lm-dtp-time-wrap]');
    if (!timeWrap || timeInput.dataset.lmTpEnhanced === 'true') {
      return { syncFromNative: () => {} };
    }
    timeInput.dataset.lmTpEnhanced = 'true';
    timeInput.classList.add('lm-dtp__native-hidden');
    timeInput.setAttribute('tabindex', '-1');
    timeInput.setAttribute('aria-hidden', 'true');

    // Keep the label linked to the visible 24h text input for accessibility.
    const label = timeWrap.querySelector('label.lm-dtp__label');
    const displayId = `${timeInput.id || 'id_expiry_time'}_24h`;
    if (label) {
      label.setAttribute('for', displayId);
    }

    const tp = document.createElement('div');
    tp.className = 'lm-tp';
    tp.dataset.lmTp = 'true';

    // Control box: 24h HH:MM text input + clock popover trigger
    const control = document.createElement('div');
    control.className = 'lm-tp__control';

    const textInput = document.createElement('input');
    textInput.type = 'text';
    textInput.id = displayId;
    textInput.className = 'lm-tp__input';
    textInput.placeholder = 'HH:MM';
    textInput.inputMode = 'numeric';
    textInput.maxLength = 5;
    textInput.autocomplete = 'off';
    textInput.setAttribute('aria-label', 'Expiry time in 24-hour format (HH:MM)');

    const trigger = document.createElement('button');
    trigger.type = 'button';
    trigger.className = 'lm-tp__trigger';
    trigger.title = 'Open 24-hour Hour & Minute picker';
    trigger.setAttribute('aria-label', 'Open Hour and Minute picker');
    trigger.setAttribute('aria-expanded', 'false');
    trigger.appendChild(buildClockIconSvg());

    control.appendChild(textInput);
    control.appendChild(trigger);

    // Inline -15m / +15m nudge controls
    const nudges = document.createElement('div');
    nudges.className = 'lm-tp__nudges';
    nudges.setAttribute('role', 'group');
    nudges.setAttribute('aria-label', 'Adjust time by 15 minutes');

    const minus15 = document.createElement('button');
    minus15.type = 'button';
    minus15.className = 'lm-tp__nudge';
    minus15.textContent = '−15m';
    minus15.title = 'Subtract 15 minutes';

    const plus15 = document.createElement('button');
    plus15.type = 'button';
    plus15.className = 'lm-tp__nudge';
    plus15.textContent = '+15m';
    plus15.title = 'Add 15 minutes';

    nudges.appendChild(minus15);
    nudges.appendChild(plus15);

    // Popover with quick times + Hour (00-23) 6x4 grid + Minute (00-55) 4x3 grid + ±1m fine stepper
    const popover = document.createElement('div');
    popover.className = 'lm-tp__popover';
    popover.setAttribute('role', 'dialog');
    popover.setAttribute('aria-label', 'Select hour and minute (24-hour)');

    const quickBar = document.createElement('div');
    quickBar.className = 'lm-tp__quick-bar';
    const quickLabel = document.createElement('span');
    quickLabel.className = 'lm-tp__quick-label';
    quickLabel.textContent = 'Common';
    quickBar.appendChild(quickLabel);

    QUICK_TIMES.forEach((qt) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'lm-tp__quick-btn';
      btn.textContent = qt;
      btn.addEventListener('click', () => {
        applyTimeValue(qt, true);
        closePopover();
      });
      quickBar.appendChild(btn);
    });

    const grids = document.createElement('div');
    grids.className = 'lm-tp__grids';

    // Hour column (00..23)
    const hourCol = document.createElement('div');
    hourCol.className = 'lm-tp__col';
    const hourTitle = document.createElement('div');
    hourTitle.className = 'lm-tp__col-title';
    hourTitle.textContent = 'Hour (00–23)';
    const hourGrid = document.createElement('div');
    hourGrid.className = 'lm-tp__hour-grid';
    const hourButtons = [];
    for (let h = 0; h < 24; h++) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'lm-tp__cell';
      btn.dataset.hour = String(h);
      btn.textContent = pad2(h);
      btn.addEventListener('click', () => {
        const current = getCurrentHM();
        applyTimeValue(`${pad2(h)}:${pad2(current.minute)}`, true);
      });
      hourGrid.appendChild(btn);
      hourButtons.push(btn);
    }
    hourCol.appendChild(hourTitle);
    hourCol.appendChild(hourGrid);

    // Minute column (00..55 step 5 + ±1m fine control)
    const minCol = document.createElement('div');
    minCol.className = 'lm-tp__col lm-tp__col--min';
    const minTitle = document.createElement('div');
    minTitle.className = 'lm-tp__col-title';
    minTitle.textContent = 'Minute';
    const minGrid = document.createElement('div');
    minGrid.className = 'lm-tp__min-grid';
    const minButtons = [];
    MINUTE_STEPS.forEach((m) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'lm-tp__cell';
      btn.dataset.minute = String(m);
      btn.textContent = pad2(m);
      btn.addEventListener('click', () => {
        const current = getCurrentHM();
        applyTimeValue(`${pad2(current.hour)}:${pad2(m)}`, true);
      });
      minGrid.appendChild(btn);
      minButtons.push(btn);
    });

    const fineRow = document.createElement('div');
    fineRow.className = 'lm-tp__fine';
    const minus1 = document.createElement('button');
    minus1.type = 'button';
    minus1.className = 'lm-tp__fine-btn';
    minus1.textContent = '−1m';
    const fineVal = document.createElement('span');
    fineVal.className = 'lm-tp__fine-val';
    fineVal.textContent = ':00';
    const plus1 = document.createElement('button');
    plus1.type = 'button';
    plus1.className = 'lm-tp__fine-btn';
    plus1.textContent = '+1m';

    minus1.addEventListener('click', () => nudgeMinutes(-1));
    plus1.addEventListener('click', () => nudgeMinutes(1));

    fineRow.appendChild(minus1);
    fineRow.appendChild(fineVal);
    fineRow.appendChild(plus1);

    minCol.appendChild(minTitle);
    minCol.appendChild(minGrid);
    minCol.appendChild(fineRow);

    grids.appendChild(hourCol);
    grids.appendChild(minCol);

    const footer = document.createElement('div');
    footer.className = 'lm-tp__footer';
    const hint = document.createElement('span');
    hint.textContent = `24-hour clock (${timeZone})`;
    const doneBtn = document.createElement('button');
    doneBtn.type = 'button';
    doneBtn.className = 'lm-tp__done';
    doneBtn.textContent = 'Done';
    doneBtn.addEventListener('click', closePopover);
    footer.appendChild(hint);
    footer.appendChild(doneBtn);

    popover.appendChild(quickBar);
    popover.appendChild(grids);
    popover.appendChild(footer);

    tp.appendChild(control);
    tp.appendChild(nudges);
    tp.appendChild(popover);
    timeWrap.appendChild(tp);

    function getCurrentHM() {
      const val = timeInput.value;
      if (val && /^\d{2}:\d{2}$/.test(val)) {
        const [h, m] = val.split(':').map(Number);
        return { hour: h, minute: m };
      }
      const nowParts = formatPartsInTz(new Date(), timeZone);
      return { hour: nowParts.hour, minute: Math.ceil(nowParts.minute / 5) * 5 % 60 };
    }

    function syncHighlights() {
      const val = timeInput.value;
      textInput.value = val || '';
      const valid = Boolean(val && /^\d{2}:\d{2}$/.test(val));
      const [h, m] = valid ? val.split(':').map(Number) : [-1, -1];
      hourButtons.forEach((btn) => {
        btn.classList.toggle('is-selected', Number(btn.dataset.hour) === h);
      });
      minButtons.forEach((btn) => {
        btn.classList.toggle('is-selected', Number(btn.dataset.minute) === m);
      });
      fineVal.textContent = valid ? `:${pad2(m)}` : ':--';
    }

    function applyTimeValue(hhmm, ensureDate) {
      if (ensureDate && hhmm && !dateInput.value) {
        const nowParts = formatPartsInTz(new Date(), timeZone);
        dateInput.value = nowParts.dateStr;
      }
      timeInput.value = hhmm;
      syncHighlights();
      onExternalChange();
    }

    function nudgeMinutes(delta) {
      const nowParts = formatPartsInTz(new Date(), timeZone);
      const baseDate = dateInput.value || nowParts.dateStr;
      const baseTime = timeInput.value || nowParts.timeStr;
      const next = addMinutesToWallDateTime(baseDate, baseTime, delta);
      dateInput.value = next.dateStr;
      timeInput.value = next.timeStr;
      syncHighlights();
      onExternalChange();
    }

    function openPopover() {
      // Close any other open picker on the page first.
      document.querySelectorAll('[data-lm-tp].is-open').forEach((other) => {
        if (other !== tp) {
          other.classList.remove('is-open');
          const otherTrig = other.querySelector('.lm-tp__trigger');
          if (otherTrig) otherTrig.setAttribute('aria-expanded', 'false');
        }
      });
      syncHighlights();
      tp.classList.add('is-open');
      trigger.setAttribute('aria-expanded', 'true');
    }

    function closePopover() {
      tp.classList.remove('is-open');
      trigger.setAttribute('aria-expanded', 'false');
    }

    trigger.addEventListener('click', (ev) => {
      ev.stopPropagation();
      if (tp.classList.contains('is-open')) {
        closePopover();
      } else {
        openPopover();
      }
    });

    textInput.addEventListener('focus', () => {
      openPopover();
    });

    textInput.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape') {
        closePopover();
        textInput.blur();
      } else if (ev.key === 'Enter') {
        ev.preventDefault();
        const parsed = parseUserTime(textInput.value);
        if (parsed !== null) {
          applyTimeValue(parsed, Boolean(parsed));
        } else {
          syncHighlights();
        }
        closePopover();
      } else if (ev.key === 'ArrowUp') {
        ev.preventDefault();
        nudgeMinutes(ev.shiftKey ? 15 : 1);
      } else if (ev.key === 'ArrowDown') {
        ev.preventDefault();
        nudgeMinutes(ev.shiftKey ? -15 : -1);
      }
    });

    textInput.addEventListener('blur', () => {
      const parsed = parseUserTime(textInput.value);
      if (parsed !== null) {
        if (parsed !== timeInput.value) {
          applyTimeValue(parsed, Boolean(parsed));
        } else {
          textInput.value = parsed;
        }
      } else {
        // Restore last valid HH:MM if user typed gibberish.
        syncHighlights();
      }
    });

    minus15.addEventListener('click', () => nudgeMinutes(-15));
    plus15.addEventListener('click', () => nudgeMinutes(15));

    document.addEventListener('click', (ev) => {
      if (!tp.contains(ev.target)) {
        closePopover();
      }
    });

    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape' && tp.classList.contains('is-open')) {
        closePopover();
      }
    });

    syncHighlights();
    return { syncFromNative: syncHighlights };
  }

  function initWidget(root) {
    const timeZone = root.dataset.timezone || 'UTC';
    const allowClear = root.dataset.allowClear === 'true';
    const dateInput = root.querySelector('input[type="date"]');
    const timeInput = root.querySelector('input[type="time"]');
    const preview = root.querySelector('[data-lm-dtp-preview]');
    const clock = root.querySelector('[data-lm-dtp-clock]');
    const chips = Array.from(root.querySelectorAll('.lm-dtp__chip'));
    const todayChip = root.querySelector('[data-lm-dtp-today]');

    if (!dateInput || !timeInput) return;

    function updateClock() {
      if (!clock) return;
      const nowParts = formatPartsInTz(new Date(), timeZone);
      clock.textContent = `Server time: ${nowParts.timeStr} · ${timeZone}`;
    }

    function refreshTodayChip() {
      if (!todayChip) return;
      const nowParts = formatPartsInTz(new Date(), timeZone);
      if (nowParts.hour >= 18) {
        todayChip.dataset.preset = 'today:23:59';
        todayChip.textContent = 'Tonight 23:59';
      } else {
        todayChip.dataset.preset = 'today:18:00';
        todayChip.textContent = 'Today 18:00';
      }
    }

    function emitState(summary, isPast) {
      root.dispatchEvent(
        new CustomEvent('lm:dtp-change', {
          bubbles: true,
          detail: {
            date: dateInput.value,
            time: timeInput.value,
            summary,
            isPast,
            timeZone,
          },
        }),
      );
    }

    function updatePreview() {
      if (!preview) return;
      preview.classList.remove('is-warning', 'is-valid');
      const d = dateInput.value;
      const t = timeInput.value;
      if (!d && !t) {
        const text = allowClear
          ? `Default 7-day bell history retention (${timeZone}).`
          : `Choose a quick pick above or enter a future date and time (${timeZone}).`;
        preview.textContent = text;
        emitState(allowClear ? 'Default (7 days)' : 'Not scheduled yet', false);
        return;
      }
      if (!d || !t) {
        preview.textContent = 'Select both date and time.';
        emitState('Incomplete date/time', false);
        return;
      }
      const mins = diffMinutesFromNowInTz(d, t, timeZone);
      const formatted = formatDisplayDate(d, t);
      if (mins <= 0) {
        preview.classList.add('is-warning');
        preview.textContent = allowClear
          ? `Selected time is in the past (${formatted}, ${timeZone}).`
          : `Selected time is in the past (${formatted}, ${timeZone}) — saving will mark this banner expired.`;
        emitState(`Expired (${formatted})`, true);
      } else {
        preview.classList.add('is-valid');
        const duration = formatDuration(mins);
        preview.textContent = allowClear
          ? `Kept in bell history for ~${duration} · until ${formatted} (${timeZone})`
          : `Live for ~${duration} · expires ${formatted} (${timeZone})`;
        emitState(`Expires in ~${duration} (${formatted})`, false);
      }
    }

    function clearActiveChips() {
      chips.forEach((chip) => chip.classList.remove('is-active'));
    }

    const enhancedTime = enhanceTimePicker(root, dateInput, timeInput, timeZone, () => {
      clearActiveChips();
      updatePreview();
    });

    function applyPreset(preset, activeButton) {
      if (preset === 'clear') {
        dateInput.value = '';
        timeInput.value = '';
        enhancedTime.syncFromNative();
        clearActiveChips();
        updatePreview();
        return;
      }

      const now = new Date();
      let targetDateStr = '';
      let targetTimeStr = '';

      if (preset.startsWith('minutes:')) {
        const minutes = Number(preset.split(':')[1]);
        const target = new Date(now.getTime() + minutes * 60 * 1000);
        const rounded = new Date(Math.ceil(target.getTime() / 60000) * 60000);
        const parts = formatPartsInTz(rounded, timeZone);
        targetDateStr = parts.dateStr;
        targetTimeStr = parts.timeStr;
      } else if (preset.startsWith('hours:')) {
        const hours = Number(preset.split(':')[1]);
        const target = new Date(now.getTime() + hours * 3600 * 1000);
        const rounded = new Date(Math.ceil(target.getTime() / 300000) * 300000);
        const parts = formatPartsInTz(rounded, timeZone);
        targetDateStr = parts.dateStr;
        targetTimeStr = parts.timeStr;
      } else if (preset.startsWith('days:')) {
        const days = Number(preset.split(':')[1]);
        const target = new Date(now.getTime() + days * 24 * 3600 * 1000);
        const rounded = new Date(Math.ceil(target.getTime() / 300000) * 300000);
        const parts = formatPartsInTz(rounded, timeZone);
        targetDateStr = parts.dateStr;
        targetTimeStr = parts.timeStr;
      } else if (preset.startsWith('today:')) {
        const parts = formatPartsInTz(now, timeZone);
        targetDateStr = parts.dateStr;
        targetTimeStr = preset.slice('today:'.length);
      } else if (preset.startsWith('tomorrow:')) {
        const tomorrow = new Date(now.getTime() + 24 * 3600 * 1000);
        const parts = formatPartsInTz(tomorrow, timeZone);
        targetDateStr = parts.dateStr;
        targetTimeStr = preset.slice('tomorrow:'.length);
      }

      if (targetDateStr && targetTimeStr) {
        dateInput.value = targetDateStr;
        timeInput.value = targetTimeStr;
        enhancedTime.syncFromNative();
        clearActiveChips();
        if (activeButton && activeButton.classList.contains('lm-dtp__chip')) {
          activeButton.classList.add('is-active');
        }
        dateInput.dispatchEvent(new Event('change', { bubbles: true }));
        timeInput.dispatchEvent(new Event('change', { bubbles: true }));
        updatePreview();
      }
    }

    dateInput.addEventListener('input', () => {
      clearActiveChips();
      updatePreview();
    });
    dateInput.addEventListener('change', () => {
      updatePreview();
    });

    root.querySelectorAll('[data-preset]').forEach((btn) => {
      btn.addEventListener('click', () => {
        refreshTodayChip();
        applyPreset(btn.dataset.preset || '', btn);
      });
    });

    const todayParts = formatPartsInTz(new Date(), timeZone);
    if (!dateInput.value) {
      dateInput.min = todayParts.dateStr;
    }

    updateClock();
    refreshTodayChip();
    updatePreview();

    window.setInterval(() => {
      updateClock();
      refreshTodayChip();
      updatePreview();
    }, 30000);
  }

  function initAll() {
    document.querySelectorAll('[data-lm-dtp]').forEach(initWidget);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initAll);
  } else {
    initAll();
  }
})();
