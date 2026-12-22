class au190_MqttCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._initialized = false;
    this._row = null;
    this._rowLoading = false;
    this._lastSchedulerJson = "";
    this._errorTimer = null;
    this._restrictionState = "locked";
    this._restrictionPendingTimer = null;
    this._restrictionUnlockTimer = null;
  }

  disconnectedCallback() {
    this._clearRestrictionTimers();
    if (this._errorTimer) {
      clearTimeout(this._errorTimer);
      this._errorTimer = null;
    }
  }

  setConfig(config) {
    if (!config.entity) {
      throw new Error("Please define an entity (e.g. switch.plug_perfume or light.bedroom_led).");
    }
    this._config = config;

    if (this._initialized) {
      this._resetRestriction();
      this._createRow();
      this._updateDialog();
    }
  }

  getCardSize() {
    return 1;
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._initialized) {
      this._render();
      this._initialized = true;
      this._updateRestrictionUI();
      this._createRow();
    }
    if (this._row) {
      this._row.hass = hass;
    }
    this._updateDialog();
  }

  _clearRestrictionTimers() {
    if (this._restrictionPendingTimer) {
      clearTimeout(this._restrictionPendingTimer);
      this._restrictionPendingTimer = null;
    }
    if (this._restrictionUnlockTimer) {
      clearTimeout(this._restrictionUnlockTimer);
      this._restrictionUnlockTimer = null;
    }
  }

  _resetRestriction() {
    this._clearRestrictionTimers();
    this._restrictionState = "locked";
    this._updateRestrictionUI();
  }

  _updateRestrictionUI() {
    if (!this._initialized) return;
    const lockEl = this.shadowRoot.getElementById("restriction-lock");
    const overlayEl = this.shadowRoot.getElementById("restriction-overlay");
    if (!lockEl || !overlayEl) return;

    const restricted = Boolean(this._config && this._config.restriction);
    if (!restricted) {
      lockEl.classList.add("hidden");
      lockEl.classList.remove("fade-out");
      overlayEl.classList.add("hidden");
      return;
    }

    lockEl.classList.remove("hidden");
    lockEl.classList.toggle("fade-out", this._restrictionState !== "locked");
    overlayEl.classList.toggle("hidden", this._restrictionState === "unlocked");
  }

  _escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text == null ? "" : String(text);
    return div.innerHTML;
  }

  /**
   * Convert between Time (HH:MM / HH:MM:SS) and Tasmota PulseTime.
   * f = 0: Time -> Tasmota PulseTime
   * f = 1: Tasmota PulseTime -> Time (HH:MM:SS)
   * f = 2: Force seconds to 0 (HH:MM)
   */
  _cfc(f, d) {
    let r = null;
    try {
      if (f === 0) {
        if (!d || typeof d !== "string") return 0;
        const a = d.split(":");
        if (a.length === 2) {
          r = (+a[0]) * 3600 + (+a[1]) * 60;
        } else if (a.length === 3) {
          r = (+a[0]) * 3600 + (+a[1]) * 60 + (+a[2]);
        } else {
          return 0;
        }
        if (!Number.isFinite(r) || r <= 0) {
          r = 0;
        } else if (r < 12) {
          r = r * 10;
        } else {
          r = r + 100;
        }
        if (r > 64900) r = 64900;
      } else if (f === 1) {
        let val = Number(d) || 0;
        if (val === 0) {
          val = 0;
        } else if (val <= 111) {
          val = val / 10;
        } else {
          val = val - 100;
        }
        const secNum = parseInt(val, 10) || 0;
        const hours = String(Math.floor(secNum / 3600)).padStart(2, "0");
        const minutes = String(Math.floor((secNum % 3600) / 60)).padStart(2, "0");
        const seconds = String(secNum % 60).padStart(2, "0");
        r = `${hours}:${minutes}:${seconds}`;
      } else if (f === 2) {
        if (!d || typeof d !== "string") return "00:00";
        const a = d.split(":");
        if (a.length === 1) {
          r = "00:00";
        } else if (a.length >= 2) {
          r = `${a[0]}:${a[1]}`;
        } else {
          r = d;
        }
      }
    } catch (e) {
      console.error("_cfc error:", e);
    }
    return r;
  }

  _sortScheduler(scheduler) {
    return [...scheduler].sort((a, b) =>
      String(a.start_time || "").localeCompare(String(b.start_time || ""))
    );
  }

  _getCurrentAu190() {
    const stateObj = this._hass && this._config ? this._hass.states[this._config.entity] : null;
    const raw = (stateObj && stateObj.attributes && stateObj.attributes.au190) || {};
    return {
      status: Array.isArray(raw.status) ? [...raw.status] : [],
      enable_countDown: Boolean(raw.enable_countDown),
      countDown: Number(raw.countDown) || 0,
      enable_scheduler: Boolean(raw.enable_scheduler),
      scheduler: Array.isArray(raw.scheduler)
        ? this._sortScheduler(raw.scheduler.map((item) => ({ ...item })))
        : [],
      Time_Remaining: Number(raw.Time_Remaining) || 0,
    };
  }

  _showSchedulerError(msg) {
    const errEl = this.shadowRoot.getElementById("sch-error");
    if (!errEl) return;
    errEl.textContent = msg;
    errEl.classList.remove("hidden");
    if (this._errorTimer) clearTimeout(this._errorTimer);
    this._errorTimer = setTimeout(() => {
      errEl.classList.add("hidden");
    }, 3000);
  }

  _clearSchedulerError() {
    const errEl = this.shadowRoot.getElementById("sch-error");
    if (errEl) {
      errEl.classList.add("hidden");
    }
  }

  _callAu190(fc, au190Data = null) {
    if (!this._hass || !this._config) return;
    const payload = {
      entity_id: this._config.entity,
      fc: fc,
    };
    if (au190Data !== null) {
      payload.au190 = au190Data;
    }
    this._hass.callService("au190_integration", "au190", payload);
  }

  _openDialog() {
    const dialog = this.shadowRoot.getElementById("info-dialog");
    if (dialog && !dialog.open) {
      dialog.style.transform = "";
      this._lastSchedulerJson = "";
      this._clearSchedulerError();
      this._updateDialog();
      dialog.showModal();
    }
  }

  _closeDialog() {
    const dialog = this.shadowRoot.getElementById("info-dialog");
    if (dialog && dialog.open) {
      dialog.close();
    }
  }

  async _createRow() {
    if (this._rowLoading || !this._config) return;
    this._rowLoading = true;

    try {
      const helpers = await window.loadCardHelpers();
      const rowConfig = {
        entity: this._config.entity,
        state_color: this._config.state_color !== undefined ? this._config.state_color : true,
      };
      if (this._config.name) rowConfig.name = this._config.name;
      if (this._config.icon) rowConfig.icon = this._config.icon;
      if (this._config.secondary_info) {
        rowConfig.secondary_info =
          this._config.secondary_info === "last_changed"
            ? "last-changed"
            : this._config.secondary_info;
      }

      const row = helpers.createRowElement(rowConfig);
      if (this._hass) {
        row.hass = this._hass;
      }

      const slot = this.shadowRoot.getElementById("row-slot");
      if (slot) {
        slot.innerHTML = "";
        slot.appendChild(row);
      }
      this._row = row;
    } finally {
      this._rowLoading = false;
    }
  }

  _render() {
    this.shadowRoot.innerHTML = `
      <style>
        :host {
          display: block;
        }
        *, *::before, *::after {
          box-sizing: border-box;
        }
        .hidden {
          display: none !important;
        }
        .row-wrapper {
          position: relative;
        }
        .icon-hotspot {
          position: absolute;
          left: 0;
          top: 50%;
          transform: translateY(-50%);
          width: 40px;
          height: 40px;
          border-radius: 50%;
          cursor: pointer;
          z-index: 2;
        }
        .icon-hotspot:hover {
          background: rgba(127, 127, 127, 0.12);
        }
        .restriction-overlay {
          position: absolute;
          inset: 0;
          z-index: 3;
          cursor: pointer;
          background: transparent;
        }
        .restriction-lock {
          position: absolute;
          left: 34px;
          top: 50%;
          transform: translateY(-50%);
          color: var(--secondary-text-color, #888);
          pointer-events: none;
          z-index: 4;
          display: flex;
          align-items: center;
          justify-content: center;
          opacity: 1;
          transition: opacity 0.45s ease;
        }
        .restriction-lock.fade-out {
          opacity: 0;
        }
        .restriction-lock ha-icon {
          --mdc-icon-size: 20px;
        }

        /* Popup Dialog - Desktop default (matches HA More Info) */
        dialog {
          border: none;
          border-radius: var(--ha-dialog-border-radius, 12px);
          padding: 0;
          width: min(560px, 92vw);
          max-width: 94vw;
          max-height: 85vh;
          background: var(--ha-dialog-surface-color, var(--card-background-color, #1c1c1c));
          color: var(--primary-text-color, #fff);
          box-shadow: 0 8px 32px rgba(0, 0, 0, 0.45);
          display: none;
          flex-direction: column;
          overflow: hidden;
          transition: width 0.2s ease, height 0.2s ease, max-width 0.2s ease;
        }
        dialog[open] {
          display: flex;
        }
        dialog.large {
          width: min(94vw, 1280px);
          height: 88vh;
          max-height: 88vh;
        }
        dialog::backdrop {
          background: rgba(0, 0, 0, 0.55);
        }

        .drag-handle-wrap {
          display: none;
          justify-content: center;
          padding-top: 10px;
          flex-shrink: 0;
          touch-action: none;
        }
        .drag-handle {
          width: 36px;
          height: 4px;
          border-radius: 2px;
          background: var(--secondary-text-color, #888);
          opacity: 0.45;
        }

        .dialog-header {
          display: flex;
          align-items: center;
          justify-content: space-between;
          padding: 16px 20px;
          border-bottom: 1px solid var(--divider-color, rgba(127, 127, 127, 0.2));
          cursor: pointer;
          user-select: none;
          flex-shrink: 0;
        }
        .dialog-title {
          font-size: 18px;
          font-weight: 500;
        }
        .close-btn {
          background: none;
          border: none;
          color: var(--secondary-text-color);
          font-size: 22px;
          cursor: pointer;
          line-height: 1;
          width: 40px;
          height: 36px;
          display: flex;
          align-items: center;
          justify-content: center;
          border-radius: 50%;
          margin-right: -4px;
        }
        .close-btn:hover {
          background: rgba(127, 127, 127, 0.15);
          color: var(--primary-text-color);
        }
        .dialog-body {
          padding: 16px 20px;
          display: flex;
          flex-direction: column;
          gap: 12px;
          overflow-y: auto;
          flex: 1;
        }

        .divider {
          height: 1px;
          background: var(--divider-color, rgba(127, 127, 127, 0.2));
          width: 100%;
        }

        .unavailable-box {
          padding: 16px;
          text-align: center;
          color: var(--secondary-text-color);
          font-weight: 500;
        }

        /* Common right action slot (40px) so all switches & icon buttons align vertically */
        .right-slot {
          width: 40px;
          display: flex;
          align-items: center;
          justify-content: center;
          flex-shrink: 0;
        }
        .right-slot ha-switch {
          transform: scale(0.75);
          transform-origin: center;
        }

        .control-row {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 10px;
          padding: 4px 0;
        }
        .control-label {
          font-size: 14px;
          font-weight: 500;
        }
        .control-right {
          display: flex;
          align-items: center;
          gap: 10px;
          min-width: 0;
        }

        input[type="time"] {
          background: transparent;
          color: var(--primary-text-color, #fff);
          border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.35));
          border-radius: 8px;
          padding: 6px 8px;
          font-size: 13px;
          font-family: inherit;
          width: 100%;
          min-width: 0;
        }
        #countdown-time {
          width: auto;
          max-width: 150px;
        }

        .remaining-label {
          font-size: 14px;
          font-weight: normal;
        }
        .remaining-time {
          font-size: 14px;
          font-weight: normal;
          font-variant-numeric: tabular-nums;
        }

        /* Scheduler section */
        .scheduler-box {
          display: flex;
          flex-direction: column;
          gap: 10px;
          padding: 4px 0;
        }
        .sch-grid {
          display: grid;
          grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) 40px;
          gap: 10px;
          align-items: center;
        }
        .sch-header {
          font-size: 13px;
          color: var(--secondary-text-color);
          font-weight: normal;
        }
        .sch-error {
          font-size: 12px;
          color: var(--error-color, #f44336);
          font-weight: 500;
          padding: 4px 2px;
        }
        .icon-action-btn {
          background: none;
          border: none;
          cursor: pointer;
          width: 40px;
          height: 36px;
          padding: 0;
          border-radius: 50%;
          display: flex;
          align-items: center;
          justify-content: center;
          color: var(--secondary-text-color);
        }
        .icon-action-btn ha-icon {
          pointer-events: none;
          --mdc-icon-size: 24px;
        }
        .icon-action-btn:hover {
          background: rgba(127, 127, 127, 0.18);
          color: var(--primary-text-color);
        }
        .icon-action-btn.add {
          color: var(--primary-color, #03a9f4);
        }
        .icon-action-btn.del {
          color: var(--error-color, #f44336);
        }

        /* Info section */
        .info-section {
          padding-top: 4px;
        }
        .info-header {
          display: flex;
          align-items: center;
          justify-content: space-between;
          margin-bottom: 6px;
        }
        .info-header-title {
          font-size: 14px;
          font-weight: 600;
        }
        .info-row {
          display: flex;
          justify-content: space-between;
          font-size: 13px;
          padding: 4px 0;
        }
        .info-key {
          color: var(--secondary-text-color);
        }
        .info-val {
          font-weight: 500;
          text-align: right;
        }
        .info-val a {
          color: var(--primary-color, #03a9f4);
          text-decoration: none;
        }
        .info-val a:hover {
          text-decoration: underline;
        }
        .empty-info {
          font-size: 13px;
          color: var(--secondary-text-color);
          font-style: italic;
        }

        /* Mobile: bottom-sheet with top gap & swipe down (matches HA More Info) */
        @media (max-width: 600px) {
          dialog,
          dialog.large {
            position: fixed;
            top: auto;
            bottom: 0;
            left: 0;
            right: 0;
            width: 100vw;
            max-width: 100vw;
            height: calc(100dvh - 48px);
            max-height: calc(100dvh - 48px);
            margin: 0;
            border-radius: 12px 12px 0 0;
            transition: transform 0.2s ease-out;
          }
          dialog[open] {
            animation: sheetSlideUp 0.2s ease-out;
          }
          .drag-handle-wrap {
            display: flex;
          }
          .dialog-header {
            cursor: default;
            padding: 10px 20px 14px;
            touch-action: none;
          }
        }

        @keyframes sheetSlideUp {
          from { transform: translateY(100%); }
          to { transform: translateY(0); }
        }
      </style>

      <div class="row-wrapper">
        <div class="icon-hotspot" id="icon-hotspot" title="Device Info & Settings"></div>
        <div class="restriction-overlay hidden" id="restriction-overlay"></div>
        <div class="restriction-lock hidden" id="restriction-lock">
          <ha-icon icon="mdi:lock-outline"></ha-icon>
        </div>
        <div id="row-slot"></div>
      </div>

      <dialog id="info-dialog">
        <div class="drag-handle-wrap" id="drag-handle">
          <div class="drag-handle"></div>
        </div>
        <div class="dialog-header" id="dialog-header" title="Click to resize">
          <div class="dialog-title" id="dialog-title"></div>
          <button class="close-btn" id="close-btn" title="Close">&times;</button>
        </div>

        <div class="dialog-body" id="dialog-body">
          <div class="unavailable-box hidden" id="unavailable-box">Unavailable</div>

          <div id="controls-wrap" style="display:flex; flex-direction:column; gap:12px;">
            <!-- CountDown -->
            <div class="control-row">
              <div class="control-label">Count down</div>
              <div class="control-right">
                <input type="time" id="countdown-time" step="1" value="00:00:00" />
                <div class="right-slot">
                  <ha-switch id="countdown-toggle"></ha-switch>
                </div>
              </div>
            </div>

            <!-- Time Remaining -->
            <div class="control-row">
              <div class="remaining-label">Time Remaining</div>
              <div class="control-right">
                <span class="remaining-time" id="remaining-time">00:00:00</span>
                <div class="right-slot">
                  <button type="button" class="icon-action-btn" id="refresh-remaining-btn" title="Refresh remaining time">
                    <ha-icon icon="mdi:refresh"></ha-icon>
                  </button>
                </div>
              </div>
            </div>

            <div class="divider"></div>

            <!-- Scheduler toggle -->
            <div class="control-row">
              <div class="control-label">Scheduler</div>
              <div class="right-slot">
                <ha-switch id="scheduler-toggle"></ha-switch>
              </div>
            </div>

            <!-- Scheduler list & add -->
            <div class="scheduler-box hidden" id="scheduler-box">
              <div class="sch-grid sch-header">
                <div>Start time</div>
                <div>Duration</div>
                <div></div>
              </div>
              <div class="sch-grid">
                <input type="time" id="new-sch-start" value="00:00" />
                <input type="time" id="new-sch-dur" step="1" value="00:05:00" />
                <button type="button" class="icon-action-btn add" id="add-scheduler-btn" title="Add schedule">
                  <ha-icon icon="mdi:plus-box"></ha-icon>
                </button>
              </div>
              <div class="sch-error hidden" id="sch-error"></div>
              <div id="scheduler-list" style="display:flex; flex-direction:column; gap:8px;"></div>
            </div>

            <div class="divider"></div>

            <!-- Device Info -->
            <div class="info-section">
              <div class="info-header">
                <div class="info-header-title">Info</div>
                <button type="button" class="icon-action-btn" id="refresh-info-btn" title="Request device info">
                  <ha-icon icon="mdi:refresh"></ha-icon>
                </button>
              </div>
              <div id="info-container"></div>
            </div>
          </div>
        </div>
      </dialog>
    `;

    // Restriction overlay:
    // 1st click fades out lock icon -> after 0.5s unlocks for 3s -> 2nd click passes straight through
    this.shadowRoot.getElementById("restriction-overlay").addEventListener("click", (e) => {
      e.stopPropagation();
      e.preventDefault();
      if (!this._config || !this._config.restriction) return;

      if (this._restrictionState === "locked") {
        this._restrictionState = "pending";
        this._updateRestrictionUI();

        this._clearRestrictionTimers();
        this._restrictionPendingTimer = setTimeout(() => {
          this._restrictionState = "unlocked";
          this._updateRestrictionUI();

          this._restrictionUnlockTimer = setTimeout(() => {
            this._restrictionState = "locked";
            this._updateRestrictionUI();
          }, 3000);
        }, 500);
      }
    });

    // Left icon click opens our custom popup
    this.shadowRoot.getElementById("icon-hotspot").addEventListener("click", (e) => {
      e.stopPropagation();
      e.preventDefault();
      this._openDialog();
    });

    const dialog = this.shadowRoot.getElementById("info-dialog");
    const headerEl = this.shadowRoot.getElementById("dialog-header");
    const dragHandleEl = this.shadowRoot.getElementById("drag-handle");
    const bodyEl = this.shadowRoot.getElementById("dialog-body");

    // Desktop: Click on dialog header toggles wide/normal size
    headerEl.addEventListener("click", (e) => {
      if (window.innerWidth <= 600) return;
      if (e.target.closest("#close-btn")) return;
      dialog.classList.toggle("large");
    });

    this.shadowRoot.getElementById("close-btn").addEventListener("click", () => this._closeDialog());

    dialog.addEventListener("click", (e) => {
      if (e.target === dialog) {
        this._closeDialog();
      }
    });

    dialog.addEventListener("close", () => {
      dialog.classList.remove("large");
      dialog.style.transform = "";
    });

    // Mobile swipe-down to close
    let startY = 0;
    let currentY = 0;
    let dragging = false;

    const onTouchStart = (e) => {
      if (window.innerWidth > 600) return;
      if (e.currentTarget === bodyEl && bodyEl.scrollTop > 0) return;
      startY = e.touches[0].clientY;
      currentY = 0;
      dragging = true;
      dialog.style.transition = "none";
    };

    const onTouchMove = (e) => {
      if (!dragging) return;
      const dy = e.touches[0].clientY - startY;
      if (dy > 0) {
        if (e.cancelable) e.preventDefault();
        currentY = dy;
        dialog.style.transform = `translateY(${dy}px)`;
      }
    };

    const onTouchEnd = () => {
      if (!dragging) return;
      dragging = false;
      dialog.style.transition = "transform 0.2s ease-out";
      if (currentY > 90) {
        dialog.style.transform = "translateY(100%)";
        setTimeout(() => {
          dialog.style.transform = "";
          this._closeDialog();
        }, 180);
      } else {
        dialog.style.transform = "";
      }
      currentY = 0;
    };

    [dragHandleEl, headerEl].forEach((el) => {
      el.addEventListener("touchstart", onTouchStart, { passive: true });
      el.addEventListener("touchmove", onTouchMove, { passive: false });
      el.addEventListener("touchend", onTouchEnd);
    });
    bodyEl.addEventListener("touchstart", onTouchStart, { passive: true });
    bodyEl.addEventListener("touchmove", onTouchMove, { passive: false });
    bodyEl.addEventListener("touchend", onTouchEnd);

    // CountDown toggle
    this.shadowRoot.getElementById("countdown-toggle").addEventListener("change", (e) => {
      const au190 = this._getCurrentAu190();
      au190.enable_countDown = Boolean(e.target.checked);
      this._callAu190(2, au190);
    });

    // CountDown time change
    this.shadowRoot.getElementById("countdown-time").addEventListener("change", (e) => {
      const au190 = this._getCurrentAu190();
      au190.countDown = this._cfc(0, e.target.value);
      this._callAu190(2, au190);
    });

    // Request remaining time (fc: 4)
    this.shadowRoot.getElementById("refresh-remaining-btn").addEventListener("click", () => {
      this._callAu190(4);
    });

    // Scheduler toggle
    this.shadowRoot.getElementById("scheduler-toggle").addEventListener("change", (e) => {
      const au190 = this._getCurrentAu190();
      au190.enable_scheduler = Boolean(e.target.checked);
      this._callAu190(2, au190);
    });

    // Add scheduler entry (prevent duplicate start_time & keep sorted)
    this.shadowRoot.getElementById("add-scheduler-btn").addEventListener("click", () => {
      const startInput = this.shadowRoot.getElementById("new-sch-start");
      const durInput = this.shadowRoot.getElementById("new-sch-dur");
      const newStart = this._cfc(2, startInput.value);
      const au190 = this._getCurrentAu190();

      const exists = au190.scheduler.some(
        (item) => this._cfc(2, item.start_time) === newStart
      );
      if (exists) {
        this._showSchedulerError(`Start time "${newStart}" already exists!`);
        return;
      }

      this._clearSchedulerError();
      au190.scheduler.push({
        start_time: newStart,
        duration: this._cfc(0, durInput.value),
      });
      au190.scheduler = this._sortScheduler(au190.scheduler);
      this._callAu190(2, au190);
    });

    // Edit or delete existing scheduler entries (event delegation)
    const schedulerList = this.shadowRoot.getElementById("scheduler-list");
    schedulerList.addEventListener("change", (e) => {
      const idx = e.target.dataset ? parseInt(e.target.dataset.idx, 10) : NaN;
      if (Number.isNaN(idx)) return;
      const au190 = this._getCurrentAu190();
      if (!au190.scheduler[idx]) return;

      if (e.target.classList.contains("sch-start")) {
        const newStart = this._cfc(2, e.target.value);
        const exists = au190.scheduler.some(
          (item, i) => i !== idx && this._cfc(2, item.start_time) === newStart
        );
        if (exists) {
          this._showSchedulerError(`Start time "${newStart}" already exists!`);
          e.target.value = au190.scheduler[idx].start_time || "00:00";
          return;
        }
        this._clearSchedulerError();
        au190.scheduler[idx].start_time = newStart;
        au190.scheduler = this._sortScheduler(au190.scheduler);
        e.target.blur();
      } else if (e.target.classList.contains("sch-dur")) {
        au190.scheduler[idx].duration = this._cfc(0, e.target.value);
      }
      this._callAu190(2, au190);
    });

    schedulerList.addEventListener("click", (e) => {
      const btn = e.target.closest(".del-sch-btn");
      if (!btn) return;
      e.stopPropagation();
      btn.blur();

      const idx = parseInt(btn.dataset.idx, 10);
      if (Number.isNaN(idx)) return;

      this._clearSchedulerError();
      const au190 = this._getCurrentAu190();
      au190.scheduler.splice(idx, 1);
      this._callAu190(2, au190);
    });

    // Request device info (fc: 3)
    this.shadowRoot.getElementById("refresh-info-btn").addEventListener("click", () => {
      this._callAu190(3);
    });
  }

  _updateDialog() {
    if (!this._hass || !this._config || !this._initialized) return;

    const stateObj = this._hass.states[this._config.entity];
    const dialogTitle = this.shadowRoot.getElementById("dialog-title");
    const unavailableBox = this.shadowRoot.getElementById("unavailable-box");
    const controlsWrap = this.shadowRoot.getElementById("controls-wrap");

    if (!stateObj) {
      dialogTitle.textContent = this._config.name || this._config.entity;
      unavailableBox.textContent = "Entity not found";
      unavailableBox.classList.remove("hidden");
      controlsWrap.classList.add("hidden");
      return;
    }

    const attrs = stateObj.attributes || {};
    const friendlyName = this._config.name || attrs.friendly_name || this._config.entity;
    dialogTitle.textContent = friendlyName;

    if (stateObj.state === "unavailable") {
      unavailableBox.textContent = "Unavailable";
      unavailableBox.classList.remove("hidden");
      controlsWrap.classList.add("hidden");
      return;
    }

    unavailableBox.classList.add("hidden");
    controlsWrap.classList.remove("hidden");

    const au190Obj = this._getCurrentAu190();

    // Update CountDown
    const countdownToggle = this.shadowRoot.getElementById("countdown-toggle");
    const countdownTimeEl = this.shadowRoot.getElementById("countdown-time");
    const remainingTimeEl = this.shadowRoot.getElementById("remaining-time");

    countdownToggle.checked = au190Obj.enable_countDown;
    if (this.shadowRoot.activeElement !== countdownTimeEl) {
      countdownTimeEl.value = this._cfc(1, au190Obj.countDown);
    }
    remainingTimeEl.textContent = this._cfc(1, au190Obj.Time_Remaining);

    // Update Scheduler toggle & visibility
    const schedulerToggle = this.shadowRoot.getElementById("scheduler-toggle");
    const schedulerBox = this.shadowRoot.getElementById("scheduler-box");

    schedulerToggle.checked = au190Obj.enable_scheduler;
    schedulerBox.classList.toggle("hidden", !au190Obj.enable_scheduler);

    // Update Scheduler list only if changed and no INPUT inside it is focused
    const schedulerList = this.shadowRoot.getElementById("scheduler-list");
    const activeEl = this.shadowRoot.activeElement;
    const editingInput =
      activeEl && activeEl.tagName === "INPUT" && schedulerList.contains(activeEl);
    const newSchedulerJson = JSON.stringify(au190Obj.scheduler);

    if (newSchedulerJson !== this._lastSchedulerJson && !editingInput) {
      this._lastSchedulerJson = newSchedulerJson;
      schedulerList.innerHTML = au190Obj.scheduler
        .map(
          (entry, idx) => `
          <div class="sch-grid">
            <input type="time" class="sch-start" data-idx="${idx}" value="${this._escapeHtml(entry.start_time || "00:00")}" />
            <input type="time" class="sch-dur" data-idx="${idx}" step="1" value="${this._escapeHtml(this._cfc(1, entry.duration || 0))}" />
            <button type="button" class="icon-action-btn del del-sch-btn" data-idx="${idx}" title="Delete">
              <ha-icon icon="mdi:delete"></ha-icon>
            </button>
          </div>
        `
        )
        .join("");
    }

    // Update Info section
    const infoContainer = this.shadowRoot.getElementById("info-container");
    const infoObj = attrs.i;
    if (infoObj && typeof infoObj === "object" && Object.keys(infoObj).length > 0) {
      const infoOrder = ["SSId", "Uptime", "Time", "IpAddress"];
      const entries = Object.entries(infoObj).sort(([a], [b]) => {
        const ia = infoOrder.indexOf(a);
        const ib = infoOrder.indexOf(b);
        if (ia !== -1 && ib !== -1) return ia - ib;
        if (ia !== -1) return -1;
        if (ib !== -1) return 1;
        return 0;
      });

      let html = "";
      for (const [k, v] of entries) {
        const safeVal = this._escapeHtml(v);
        const valHtml =
          k === "IpAddress" && v
            ? `<a href="http://${safeVal}" target="_blank" rel="noopener noreferrer">${safeVal}</a>`
            : safeVal;
        html += `
          <div class="info-row">
            <span class="info-key">${this._escapeHtml(k)}:</span>
            <span class="info-val">${valHtml}</span>
          </div>
        `;
      }
      infoContainer.innerHTML = html;
    } else {
      infoContainer.innerHTML = `<div class="empty-info">No device info received yet.</div>`;
    }
  }
}

customElements.define("au190-integration", au190_MqttCard);

window.customCards = window.customCards || [];
window.customCards.push({
  type: "au190-integration",
  name: "au190 MQTT Card",
  description: "Original MQTT Switch & Light row with custom popup (CountDown, Scheduler & Device Info).",
});