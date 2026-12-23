/**
 * Trackwise Tax Consultant UAE – front-end behaviour.
 *
 * All page behaviour lives in this file and is wired up through data-
 * attributes. Templates contain no inline <script> or on* handlers, so the
 * Content-Security-Policy can forbid inline scripts and block injected code.
 */
(function () {
  "use strict";

  const VAT_RATE = 0.05;

  function money(n) {
    return (Math.round((Number(n) || 0) * 100) / 100).toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
  }

  function onReady(fn) {
    if (document.readyState !== "loading") fn();
    else document.addEventListener("DOMContentLoaded", fn);
  }

  onReady(function () {
    // Bootstrap tooltips
    if (window.bootstrap && bootstrap.Tooltip) {
      document.querySelectorAll('[data-bs-toggle="tooltip"]').forEach((el) => new bootstrap.Tooltip(el));
    }

    // TRN inputs: digits only, max 15
    document.querySelectorAll('input[data-format="trn"]').forEach((input) => {
      input.addEventListener("input", function () {
        if (!/^pending/i.test(this.value)) this.value = this.value.replace(/\D/g, "").slice(0, 15);
      });
    });

    // <select data-autosubmit> submits its form on change
    document.querySelectorAll("[data-autosubmit]").forEach((el) => {
      el.addEventListener("change", () => el.form && el.form.submit());
    });

    // <form data-confirm="..."> asks before submitting
    document.querySelectorAll("form[data-confirm]").forEach((form) => {
      form.addEventListener("submit", (event) => {
        if (!window.confirm(form.dataset.confirm)) event.preventDefault();
      });
    });

    // [data-action="print"]
    document.querySelectorAll('[data-action="print"]').forEach((el) => {
      el.addEventListener("click", () => window.print());
    });

    // [data-copy="#inputId"] copies that input's value
    document.querySelectorAll("[data-copy]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const input = document.querySelector(btn.dataset.copy);
        if (!input) return;
        input.select();
        const done = () => {
          const original = btn.innerHTML;
          btn.textContent = "Copied";
          setTimeout(() => (btn.innerHTML = original), 1500);
        };
        if (navigator.clipboard && window.isSecureContext) {
          navigator.clipboard.writeText(input.value).then(done, () => document.execCommand("copy") && done());
        } else if (document.execCommand("copy")) {
          done();
        }
      });
    });

    // Re-open a modal that had validation errors
    document.querySelectorAll(".modal[data-open-on-load]").forEach((el) => {
      if (window.bootstrap && bootstrap.Modal) bootstrap.Modal.getOrCreateInstance(el).show();
    });

    // Mobile sidebar toggle
    const toggle = document.getElementById("sidebarToggle");
    if (toggle) {
      toggle.addEventListener("click", () => document.body.classList.toggle("sidebar-open"));
    }

    initClientForm();
    initVatPreview();
    initInvoiceForm();
  });

  // ---------------------------------------------------------------------
  // Client form: show VAT / CT panels, fill "pending" placeholders
  // ---------------------------------------------------------------------
  function initClientForm() {
    const vat = document.getElementById("id_is_vat_registered");
    const ct = document.getElementById("id_is_corporate_tax_registered");
    const pending = document.getElementById("id_is_trn_pending");
    const vatPanel = document.getElementById("vatDetailsPanel");
    const ctPanel = document.getElementById("ctDetailsPanel");
    if (!vat && !ct && !pending) return;

    function sync() {
      if (vat && vatPanel) vatPanel.style.display = vat.checked ? "block" : "none";
      if (ct && ctPanel) ctPanel.style.display = ct.checked ? "block" : "none";
    }
    function syncPending() {
      const trn = document.getElementById("id_trn");
      const ctTrn = document.getElementById("id_corporate_tax_trn");
      const licence = document.getElementById("id_trade_license_no");
      if (!pending) return;
      if (pending.checked) {
        if (trn && !trn.value.trim()) trn.value = "Pending FTA Registration";
        if (ctTrn && !ctTrn.value.trim()) ctTrn.value = "Pending FTA Registration";
        if (licence && !licence.value.trim()) licence.value = "Pending Issuance";
      } else {
        if (trn && trn.value === "Pending FTA Registration") trn.value = "";
        if (ctTrn && ctTrn.value === "Pending FTA Registration") ctTrn.value = "";
      }
    }
    [vat, ct].forEach((el) => el && el.addEventListener("change", sync));
    if (pending) pending.addEventListener("change", syncPending);
    sync();
  }

  // ---------------------------------------------------------------------
  // VAT form: live preview of the calculated 5% output VAT
  // ---------------------------------------------------------------------
  function initVatPreview() {
    document.querySelectorAll("[data-vat-preview]").forEach((out) => {
      const sources = document.querySelectorAll(out.dataset.vatPreview);
      if (!sources.length) return;
      // Per-line rounding, like the server.
      const update = () => {
        let total = 0;
        sources.forEach((s) => (total += Math.round((Number(s.value) || 0) * VAT_RATE * 100) / 100));
        out.value = money(total);
      };
      sources.forEach((s) => s.addEventListener("input", update));
      update();
    });
  }

  // ---------------------------------------------------------------------
  // Invoice form: add lines and preview totals (the server recalculates)
  // ---------------------------------------------------------------------
  function initInvoiceForm() {
    const table = document.getElementById("invoiceLines");
    if (!table) return;
    const body = table.querySelector("tbody");
    const template = document.getElementById("emptyLine");
    const totalForms = document.getElementById("id_items-TOTAL_FORMS");

    function recalc() {
      let subtotal = 0;
      let vat = 0;
      body.querySelectorAll("tr.invoice-line").forEach((row) => {
        const qtyInput = row.querySelector('[data-line="qty"]');
        const qty = qtyInput ? Number(qtyInput.value) || 0 : 1;
        const price = Number((row.querySelector('[data-line="price"]') || {}).value) || 0;
        const category = (row.querySelector('[data-line="vat"]') || {}).value;
        const deleted = row.querySelector('input[type="checkbox"][name$="-DELETE"]');
        const line = Math.round(qty * price * 100) / 100;
        const lineVat = category === "standard" ? Math.round(line * VAT_RATE * 100) / 100 : 0;
        const cell = row.querySelector("[data-line-total]");
        if (cell) cell.textContent = money(line + lineVat);
        if (deleted && deleted.checked) return;
        subtotal += line;
        vat += lineVat;
      });
      const set = (sel, v) => {
        const el = document.querySelector(sel);
        if (el) el.textContent = money(v);
      };
      set("[data-invoice-subtotal]", subtotal);
      set("[data-invoice-vat]", vat);
      set("[data-invoice-total]", subtotal + vat);
    }

    body.addEventListener("input", recalc);
    body.addEventListener("change", recalc);

    const addButton = document.querySelector('[data-action="add-invoice-line"]');
    if (addButton && template && totalForms) {
      addButton.addEventListener("click", () => {
        const index = Number(totalForms.value);
        const html = template.innerHTML.replace(/__prefix__/g, String(index));
        body.insertAdjacentHTML("beforeend", html);
        totalForms.value = String(index + 1);
      });
    }
    recalc();
  }
})();
