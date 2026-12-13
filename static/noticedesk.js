(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));
  let toastTimer;

  function showToast(message, isError = false) {
    const toast = $("#toast");
    if (!toast) return;
    toast.textContent = message;
    toast.classList.toggle("is-error", isError);
    toast.classList.add("is-visible");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => toast.classList.remove("is-visible"), 2600);
  }

  function setMessage(element, message, isError = false) {
    if (!element) return;
    element.textContent = message || "";
    element.classList.toggle("is-error", Boolean(isError));
    element.classList.toggle("is-success", Boolean(message) && !isError);
  }

  async function readResponse(response) {
    const contentType = response.headers.get("content-type") || "";
    let data = null;
    if (contentType.includes("application/json")) {
      data = await response.json();
    } else {
      const text = await response.text();
      data = text ? { detail: text } : null;
    }
    if (!response.ok) {
      const detail = data && data.detail;
      const message = Array.isArray(detail)
        ? detail.map((item) => item.msg || "Invalid input").join("; ")
        : detail || `Request failed (${response.status})`;
      throw new Error(message);
    }
    return data;
  }

  async function requestJson(url, method = "GET", payload) {
    const options = { method, headers: { Accept: "application/json" }, credentials: "same-origin" };
    if (payload !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(payload);
    }
    return readResponse(await fetch(url, options));
  }

  function parseAmount(value) {
    const text = String(value || "").trim();
    if (!/^(?:₹\s*)?[\d,]+(?:\.\d{1,2})?$/.test(text)) return null;
    const number = Number(text.replace(/[₹,\s]/g, ""));
    return Number.isFinite(number) ? number : null;
  }

  function formatAmount(value) {
    const number = parseAmount(value);
    if (number === null) return String(value || "");
    return `₹${new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 }).format(number)}`;
  }

  async function copyText(value) {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(value);
      return;
    }
    const field = document.createElement("textarea");
    field.value = value;
    field.setAttribute("readonly", "");
    field.className = "copy-fallback";
    document.body.append(field);
    field.select();
    const copied = document.execCommand("copy");
    field.remove();
    if (!copied) throw new Error("Copy is not available in this browser.");
  }

  document.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-copy]");
    if (!button) return;
    event.preventDefault();
    try {
      await copyText(button.dataset.copy || "");
      showToast(button.dataset.copyToast || "Copied to clipboard");
    } catch (error) {
      showToast(error.message || "Could not copy this link.", true);
    }
  });

  const menuToggle = $("[data-menu-toggle]");
  const sidebar = $("#primary-navigation");
  const mobileBackdrop = $("[data-mobile-backdrop]");
  const collapseToggle = $("[data-sidebar-collapse]");
  const collapsedStorageKey = "noticedesk-sidebar-collapsed";

  function closeMobileDrawer() {
    sidebar?.classList.remove("is-open");
    document.body.classList.remove("nav-open");
    if (mobileBackdrop) mobileBackdrop.hidden = true;
    menuToggle?.setAttribute("aria-expanded", "false");
    menuToggle?.setAttribute("aria-label", "Open navigation");
  }

  if (menuToggle && sidebar) {
    menuToggle.addEventListener("click", () => {
      if (sidebar.classList.contains("is-open")) {
        closeMobileDrawer();
      } else {
        sidebar.classList.add("is-open");
        document.body.classList.add("nav-open");
        if (mobileBackdrop) mobileBackdrop.hidden = false;
        menuToggle.setAttribute("aria-expanded", "true");
        menuToggle.setAttribute("aria-label", "Close navigation");
      }
    });
    sidebar.addEventListener("click", (event) => {
      if (event.target.closest("a")) {
        closeMobileDrawer();
      }
    });
  }
  mobileBackdrop?.addEventListener("click", closeMobileDrawer);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && sidebar?.classList.contains("is-open")) closeMobileDrawer();
  });
  window.addEventListener("resize", () => {
    if (window.innerWidth >= 900) closeMobileDrawer();
  });

  function setSidebarCollapsed(collapsed) {
    document.body.classList.toggle("sidebar-collapsed", collapsed);
    if (collapseToggle) {
      const label = collapsed ? "Expand sidebar" : "Collapse sidebar";
      collapseToggle.setAttribute("aria-label", label);
      collapseToggle.setAttribute("title", label);
      collapseToggle.setAttribute("aria-expanded", String(!collapsed));
    }
  }
  setSidebarCollapsed(window.localStorage.getItem(collapsedStorageKey) === "true");
  collapseToggle?.addEventListener("click", () => {
    const collapsed = !document.body.classList.contains("sidebar-collapsed");
    setSidebarCollapsed(collapsed);
    window.localStorage.setItem(collapsedStorageKey, String(collapsed));
  });

  const connectDialog = $("#mcp-dialog");
  function openConnectDialog() {
    if (connectDialog && !connectDialog.open) connectDialog.showModal();
  }
  document.addEventListener("click", (event) => {
    const link = event.target.closest("[data-open-connect]");
    if (!link || window.location.pathname !== "/") return;
    event.preventDefault();
    openConnectDialog();
  });
  $$("[data-dialog-close]").forEach((button) => button.addEventListener("click", () => connectDialog?.close()));
  if (connectDialog) {
    connectDialog.addEventListener("click", (event) => {
      if (event.target === connectDialog) connectDialog.close();
    });
  }
  if (window.location.pathname === "/" && new URLSearchParams(window.location.search).get("connect") === "1") {
    openConnectDialog();
  }

  function initDashboard() {
    const rows = $$("[data-notice-row]");
    if (!rows.length) return;
    const tbody = $("#notice-table tbody");
    const search = $("#notice-search");
    const sort = $("#notice-sort");
    const filteredEmpty = $("#filtered-empty");
    const tabs = $$("[data-status-filter]");
    const quickCards = $$("[data-quick-filter]");
    let statusFilter = "all";
    let quickFilter = "all";
    let urgentShortcutActive = false;

    $$("[data-progress]").forEach((fill) => {
      const received = Number(fill.dataset.received) || 0;
      const total = Number(fill.dataset.total) || 0;
      const percent = total ? Math.max(0, Math.min(100, received / total * 100)) : 100;
      fill.style.width = `${percent}%`;
      const meter = fill.parentElement;
      if (meter) {
        meter.setAttribute("aria-valuenow", String(received));
        meter.setAttribute("aria-valuemax", String(Math.max(total, 1)));
      }
    });
    $$(".amount-value").forEach((element) => {
      const formatted = formatAmount(element.dataset.amount);
      if (formatted) element.textContent = formatted;
    });

    function updateView() {
      const query = (search?.value || "").trim().toLowerCase();
      let visible = 0;
      rows.forEach((row) => {
        const status = row.dataset.status;
        const days = Number(row.dataset.days);
        const pending = Number(row.dataset.pending);
        const queryMatches = !query || (row.dataset.search || "").includes(query);
        const statusMatches = statusFilter === "all" || status === statusFilter;
        let quickMatches = true;
        if (quickFilter === "open") quickMatches = status !== "closed";
        if (quickFilter === "pending") quickMatches = pending > 0 && status !== "closed";
        if (quickFilter === "due7") quickMatches = days >= 0 && days <= 7 && status !== "closed";
        const show = queryMatches && statusMatches && quickMatches;
        row.hidden = !show;
        if (show) visible += 1;
      });
      if (filteredEmpty) filteredEmpty.hidden = visible !== 0;
      if (sort && tbody) {
        const ordered = rows.slice().sort((left, right) => {
          if (sort.value === "amount") {
            return (parseAmount(right.dataset.amount) || 0) - (parseAmount(left.dataset.amount) || 0);
          }
          if (sort.value === "pending") {
            return Number(right.dataset.pending) - Number(left.dataset.pending)
              || Number(left.dataset.days) - Number(right.dataset.days);
          }
          const dateOrder = (left.dataset.deadline || "").localeCompare(right.dataset.deadline || "");
          return dateOrder || Number(left.dataset.days) - Number(right.dataset.days);
        });
        ordered.forEach((row) => tbody.append(row));
      }
    }

    search?.addEventListener("input", updateView);
    sort?.addEventListener("change", updateView);
    tabs.forEach((tab) => tab.addEventListener("click", () => {
      statusFilter = tab.dataset.statusFilter || "all";
      quickFilter = "all";
      urgentShortcutActive = false;
      tabs.forEach((item) => {
        const active = item === tab;
        item.classList.toggle("is-active", active);
        item.setAttribute("aria-pressed", String(active));
      });
      quickFilter = "all";
      quickCards.forEach((card) => {
        card.classList.remove("is-selected");
        card.setAttribute("aria-pressed", "false");
      });
      updateView();
    }));
    quickCards.forEach((card) => card.addEventListener("click", () => {
      const requested = card.dataset.quickFilter || "all";
      const urgentShortcut = requested === "urgent";
      if (urgentShortcut) {
        quickFilter = "all";
        urgentShortcutActive = !urgentShortcutActive;
        statusFilter = urgentShortcutActive ? "red" : "all";
      } else {
        urgentShortcutActive = false;
        quickFilter = quickFilter === requested ? "all" : requested;
        statusFilter = "all";
      }
      tabs.forEach((tab) => {
        const active = quickFilter === "all" && tab.dataset.statusFilter === statusFilter;
        tab.classList.toggle("is-active", active);
        tab.setAttribute("aria-pressed", String(active));
      });
      quickCards.forEach((item) => {
        const active = item === card && quickFilter !== "all";
        item.classList.toggle("is-selected", active);
        item.setAttribute("aria-pressed", String(active));
      });
      updateView();
    }));
    updateView();
  }

  function formMessage(form) {
    return $("[data-form-message]", form);
  }

  async function submitLogin(form) {
    const message = formMessage(form);
    const button = $('button[type="submit"]', form);
    if (button) button.disabled = true;
    setMessage(message, "");
    try {
      await requestJson("/api/login", "POST", {
        email: form.elements.email.value,
        password: form.elements.password.value,
      });
      window.location.assign("/");
    } catch (error) {
      setMessage(message, error.message || "Unable to sign in.", true);
      form.elements.password.focus();
    } finally {
      if (button) button.disabled = false;
    }
  }

  async function submitClientCreate(form) {
    const message = formMessage(form);
    const result = $("[data-client-result]", form);
    const button = $('button[type="submit"]', form);
    if (button) button.disabled = true;
    setMessage(message, "");
    try {
      const client = await requestJson("/api/clients", "POST", {
        name: form.elements.name.value,
        phone: form.elements.phone.value || null,
      });
      if (result) {
        result.classList.remove("is-hidden");
        result.classList.add("is-success");
        result.textContent = `Client created. Private link: ${client.client_url}`;
      }
      form.reset();
      showToast("Client created");
    } catch (error) {
      setMessage(message, error.message || "Could not create this client.", true);
    } finally {
      if (button) button.disabled = false;
    }
  }

  async function submitNoticeCreate(form) {
    const message = formMessage(form);
    const button = $('button[type="submit"]', form);
    const documents = $$('[name="required_documents"]', form)
      .map((input) => input.value.trim())
      .filter(Boolean);
    if (button) button.disabled = true;
    setMessage(message, "");
    try {
      const notice = await requestJson("/api/notices", "POST", {
        client_id: Number(form.elements.client_id.value),
        notice_type: form.elements.notice_type.value,
        period: form.elements.period.value,
        issue_summary: form.elements.issue_summary.value,
        amount: form.elements.amount.value.trim() || null,
        deadline: form.elements.deadline.value,
        client_explanation: form.elements.client_explanation.value,
        ca_notes: form.elements.ca_notes.value,
        required_documents: documents,
      });
      showToast("Notice created");
      window.location.assign(`/cases/${notice.notice_id || notice.id}`);
    } catch (error) {
      setMessage(message, error.message || "Could not create this notice.", true);
    } finally {
      if (button) button.disabled = false;
    }
  }

  const noticeDocuments = $("#notice-documents");
  const documentTemplate = noticeDocuments && $(".document-input-row", noticeDocuments);
  $("[data-add-document]")?.addEventListener("click", () => {
    if (!documentTemplate || !noticeDocuments) return;
    const row = documentTemplate.cloneNode(true);
    const input = $("input", row);
    if (input) input.value = "";
    noticeDocuments.append(row);
    input?.focus();
  });
  noticeDocuments?.addEventListener("click", (event) => {
    const remove = event.target.closest("[data-remove-document]");
    if (!remove) return;
    const row = remove.closest(".document-input-row");
    const rows = $$(".document-input-row", noticeDocuments);
    if (rows.length === 1) {
      const input = $("input", rows[0]);
      if (input) input.value = "";
    } else {
      row?.remove();
    }
  });

  function noticeIdFromPath() {
    const match = window.location.pathname.match(/^\/cases\/(\d+)/);
    return match ? match[1] : "";
  }

  function setStickySave(isVisible) {
    const sticky = $("[data-sticky-save]");
    if (!sticky) return;
    sticky.classList.toggle("is-visible", isVisible);
    sticky.setAttribute("aria-hidden", String(!isVisible));
  }

  async function submitCaseSettings(form) {
    const message = formMessage(form);
    const button = $('button[type="submit"]', form);
    if (button) button.disabled = true;
    setMessage(message, "");
    try {
      const updated = await requestJson(`/api/notices/${noticeIdFromPath()}`, "PUT", {
        deadline: form.elements.deadline.value,
        amount: form.elements.amount.value.trim() || null,
        ca_notes: form.elements.ca_notes.value,
        is_closed: form.elements.is_closed.value === "true",
      });
      const amount = $(".summary-value.amount-value");
      if (amount) {
        amount.dataset.amount = updated.amount || "";
        amount.textContent = updated.amount ? formatAmount(updated.amount) : "Not specified";
      }
      const deadlineCount = $(".deadline-count");
      if (deadlineCount) {
        const days = Number(updated.days_left);
        deadlineCount.textContent = updated.status === "CLOSED"
          ? "Case closed"
          : days < 0 ? `Overdue by ${Math.abs(days)} days`
            : days === 0 ? "Due today" : `${days} days left`;
      }
      const deadlineSub = $(".deadline-sub");
      if (deadlineSub) deadlineSub.textContent = `${formatDate(updated.deadline)} · ${updated.status_reason}`;
      const statusBadge = $(".page-actions .status-pill");
      if (statusBadge) {
        statusBadge.className = `status-pill status-pill--${String(updated.status).toLowerCase()}`;
        const dot = document.createElement("span");
        dot.className = "status-dot";
        dot.setAttribute("aria-hidden", "true");
        statusBadge.replaceChildren(dot, document.createTextNode(updated.status));
      }
      form.dataset.dirty = "false";
      setStickySave(false);
      setMessage(message, "Case settings saved.");
      showToast("Case changes saved");
    } catch (error) {
      setMessage(message, error.message || "Could not save case changes.", true);
    } finally {
      if (button) button.disabled = false;
    }
  }

  async function submitExplanation(form) {
    const message = formMessage(form);
    const button = $('button[type="submit"]', form);
    if (button) button.disabled = true;
    setMessage(message, "");
    try {
      await requestJson(`/api/notices/${noticeIdFromPath()}`, "PUT", {
        client_explanation: form.elements.client_explanation.value,
        explanation_approved: true,
      });
      const badge = $(".card-heading .status-pill", form.closest("section"));
      if (badge) {
        badge.className = "status-pill status-pill--green";
        badge.textContent = "Approved";
      }
      setMessage(message, "Explanation approved and shared with the client.");
      showToast("Explanation approved");
    } catch (error) {
      setMessage(message, error.message || "Could not save the explanation.", true);
    } finally {
      if (button) button.disabled = false;
    }
  }

  function createChecklistCard(item) {
    const article = document.createElement("article");
    article.className = "checklist-item";
    article.dataset.checklistItem = String(item.id);
    const head = document.createElement("div");
    head.className = "checklist-item-head";
    const title = document.createElement("h3");
    title.className = "checklist-item-name";
    title.textContent = item.description;
    const pill = document.createElement("span");
    pill.className = `item-status-pill item-status--${String(item.status).replaceAll("_", "-")}`;
    pill.textContent = String(item.status).replaceAll("_", " ");
    head.append(title, pill);
    const note = document.createElement("p");
    note.className = "checklist-note";
    note.textContent = item.client_note ? `Client note: ${item.client_note}` : "No note from the client yet.";
    const form = document.createElement("form");
    form.className = "checklist-form";
    form.dataset.checklistForm = "";
    const label = document.createElement("label");
    label.className = "is-hidden";
    label.textContent = "Document status";
    const select = document.createElement("select");
    select.className = "status-select";
    select.name = "status";
    [["pending", "Pending"], ["client_sent", "Client says sent"], ["received", "Received"]].forEach(([value, text]) => {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = text;
      option.selected = item.status === value;
      select.append(option);
    });
    label.htmlFor = `added-item-status-${item.id}`;
    select.id = label.htmlFor;
    const hidden = document.createElement("input");
    hidden.type = "hidden";
    hidden.name = "client_note";
    hidden.value = item.client_note || "";
    const save = document.createElement("button");
    save.className = "button button-secondary button-small";
    save.type = "submit";
    save.textContent = "Save status";
    form.append(label, select, hidden, save);
    article.append(head, note, form);
    return article;
  }

  async function submitChecklistUpdate(form) {
    const item = form.closest("[data-checklist-item]");
    if (!item) return;
    const itemId = item.dataset.checklistItem;
    const button = $('button[type="submit"]', form);
    if (button) button.disabled = true;
    try {
      const updated = await requestJson(`/api/checklist-items/${itemId}`, "PATCH", {
        status: form.elements.status.value,
        client_note: form.elements.client_note.value,
      });
      const replacement = createChecklistCard(updated);
      item.replaceWith(replacement);
      showToast("Document status updated");
    } catch (error) {
      showToast(error.message || "Could not update this document.", true);
    } finally {
      if (button && button.isConnected) button.disabled = false;
    }
  }

  async function submitAddDocument(form) {
    const message = $("[data-document-message]");
    const button = $('button[type="submit"]', form);
    if (button) button.disabled = true;
    setMessage(message, "");
    try {
      const item = await requestJson(`/api/notices/${noticeIdFromPath()}/items`, "POST", {
        description: form.elements.description.value.trim(),
      });
      let list = $(".checklist-list");
      if (!list) {
        list = document.createElement("div");
        list.className = "checklist-list";
        const empty = form.parentElement.querySelector(".empty-message");
        if (empty) empty.remove();
        form.before(list);
      }
      list.append(createChecklistCard(item));
      form.reset();
      setMessage(message, "Document added to the checklist.");
      showToast("Document added");
    } catch (error) {
      setMessage(message, error.message || "Could not add this document.", true);
    } finally {
      if (button) button.disabled = false;
    }
  }

  const caseForm = $("[data-case-form]");
  if (caseForm) {
    ["input", "change"].forEach((eventName) => caseForm.addEventListener(eventName, () => {
      caseForm.dataset.dirty = "true";
      setStickySave(true);
      setMessage(formMessage(caseForm), "");
    }));
  }

  document.addEventListener("submit", (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement)) return;
    if (form.matches("[data-login-form]")) {
      event.preventDefault();
      submitLogin(form);
    } else if (form.matches("[data-client-create-form]")) {
      event.preventDefault();
      submitClientCreate(form);
    } else if (form.matches("[data-notice-create-form]")) {
      event.preventDefault();
      submitNoticeCreate(form);
    } else if (form.matches("[data-case-form]")) {
      event.preventDefault();
      submitCaseSettings(form);
    } else if (form.matches("[data-explanation-form]")) {
      event.preventDefault();
      submitExplanation(form);
    } else if (form.matches("[data-checklist-form]")) {
      event.preventDefault();
      submitChecklistUpdate(form);
    } else if (form.matches("[data-add-document-form]")) {
      event.preventDefault();
      submitAddDocument(form);
    }
  });

  function localDaysLeft(dateString) {
    const parts = String(dateString || "").split("-").map(Number);
    if (parts.length !== 3 || parts.some((part) => !Number.isFinite(part))) return null;
    const due = new Date(parts[0], parts[1] - 1, parts[2]);
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    due.setHours(0, 0, 0, 0);
    return Math.round((due - today) / 86400000);
  }

  function formatDateWithWeekday(dateString) {
    const parts = String(dateString || "").split("-").map(Number);
    if (parts.length !== 3 || parts.some((part) => !Number.isFinite(part))) return String(dateString || "");
    return new Intl.DateTimeFormat("en-IN", {
      weekday: "long",
      day: "2-digit",
      month: "short",
      year: "numeric",
    }).format(new Date(parts[0], parts[1] - 1, parts[2]));
  }

  function textElement(tag, className, value) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (value !== undefined && value !== null) element.textContent = String(value);
    return element;
  }

  function createClientDocument(notice, item) {
    const article = textElement("article", "client-document");
    article.dataset.itemStatus = item.status;
    article.dataset.noticeId = String(notice.id);
    article.classList.toggle("client-document--pending", item.status === "pending");
    article.classList.toggle("client-document--sent", item.status === "client_sent");
    article.classList.toggle("client-document--received", item.status === "received");

    const heading = textElement("div", "client-document-heading");
    heading.append(textElement("p", "client-document-description", item.description));
    const statusLabels = {
      pending: "Needed",
      client_sent: "✓ You marked as sent",
      received: "✓ Received by your CA",
    };
    const statusClass = item.status === "received"
      ? "client-document-status-chip--received"
      : item.status === "client_sent" ? "client-document-status-chip--sent" : "client-document-status-chip--pending";
    heading.append(textElement("span", `client-document-status-chip ${statusClass}`, statusLabels[item.status] || "Needed"));
    article.append(heading);

    if (item.client_note) {
      article.append(textElement("p", "client-document-note", `Your note: ${item.client_note}`));
    }
    if (item.status === "received") return article;

    const form = document.createElement("form");
    form.className = "client-document-form";
    form.dataset.clientItem = String(item.id);
    form.dataset.noticeId = String(notice.id);

    const label = textElement("label", "", "Optional short note for your CA");
    label.htmlFor = `client-note-${item.id}`;
    const input = document.createElement("input");
    input.id = label.htmlFor;
    input.name = "client_note";
    input.type = "text";
    input.maxLength = 500;
    input.placeholder = "For example, sent by email today";
    input.value = item.client_note || "";

    const button = document.createElement("button");
    button.className = "button button-primary";
    button.type = "submit";
    button.textContent = item.status === "client_sent" ? "Update note" : "I've sent it";
    form.append(label, input, button);
    article.append(form);
    return article;
  }

  function createClientNotice(notice) {
    const cards = document.createDocumentFragment();
    const noticeId = String(notice.id);
    const items = Array.isArray(notice.checklist_items) ? [...notice.checklist_items] : [];
    const daysLeft = localDaysLeft(notice.deadline);
    const countdown = notice.status === "CLOSED"
      ? "This case is closed"
      : daysLeft === null ? "Deadline details unavailable"
        : daysLeft < 0 ? `Overdue by ${Math.abs(daysLeft)} ${Math.abs(daysLeft) === 1 ? "day" : "days"}`
          : daysLeft === 0 ? "Due today"
            : `${daysLeft} ${daysLeft === 1 ? "day" : "days"} left`;
    const urgencyClass = notice.status === "CLOSED" || daysLeft === null || daysLeft > 15
      ? "client-deadline--calm"
      : daysLeft <= 5 ? "client-deadline--red" : "client-deadline--amber";

    const deadline = textElement("section", `card client-deadline-card ${urgencyClass}`);
    deadline.dataset.noticeId = noticeId;
    deadline.append(
      textElement("p", "client-card-eyebrow", "Response deadline"),
      textElement("p", "client-deadline-count", countdown),
      textElement("p", "client-deadline-date", `Reply due by ${formatDateWithWeekday(notice.deadline)}`),
      textElement("p", "client-deadline-reason", notice.status_reason || ""),
    );
    cards.append(deadline);

    const completed = items.filter((item) => item.status === "received").length;
    const stillNeeded = Math.max(0, items.length - completed);
    const percent = items.length ? Math.round(completed / items.length * 100) : 0;
    const progress = textElement("section", "card client-progress-card");
    progress.dataset.noticeId = noticeId;
    progress.append(textElement(
      "p",
      "client-progress-label",
      items.length
        ? `${completed} of ${items.length} documents done · ${stillNeeded} still needed`
        : "No documents requested yet",
    ));
    const progressTrack = textElement("div", "client-progress-track");
    progressTrack.setAttribute("role", "progressbar");
    progressTrack.setAttribute("aria-label", "Documents received");
    progressTrack.setAttribute("aria-valuemin", "0");
    progressTrack.setAttribute("aria-valuemax", String(items.length || 1));
    progressTrack.setAttribute("aria-valuenow", String(completed));
    const progressFill = textElement("div", "client-progress-fill");
    progressFill.style.width = `${percent}%`;
    progressTrack.append(progressFill);
    progress.append(progressTrack);
    cards.append(progress);

    const details = textElement("section", "card client-details-card");
    details.dataset.noticeId = noticeId;
    details.append(textElement("h2", "client-card-heading", "Key details"));
    const detailGrid = textElement("dl", "client-detail-grid");
    [
      ["Notice type", notice.notice_type],
      ["Period", notice.period],
      ["Amount", notice.amount || "Not specified"],
      ["Notice date", formatDateWithWeekday(notice.notice_date)],
      ["Reply due by", formatDateWithWeekday(notice.deadline)],
    ].forEach(([label, value]) => {
      const item = textElement("div", "client-detail-item");
      item.append(textElement("dt", "client-detail-label", label), textElement("dd", "client-detail-value", value));
      detailGrid.append(item);
    });
    details.append(detailGrid);
    cards.append(details);

    const about = textElement("section", "card client-copy-card");
    about.dataset.noticeId = noticeId;
    about.append(
      textElement("h2", "client-card-heading", "About this notice"),
      textElement("p", "client-readable-copy", notice.issue_summary || "Your CA has not added a notice summary yet."),
    );
    cards.append(about);

    const explanation = textElement("section", "card client-copy-card");
    explanation.dataset.noticeId = noticeId;
    explanation.append(textElement("h2", "client-card-heading", "What this means for you"));
    explanation.append(textElement(
      "p",
      "client-readable-copy",
      notice.explanation_approved && notice.client_explanation
        ? notice.client_explanation
        : "Your CA is preparing a simple explanation for you.",
    ));
    cards.append(explanation);

    const checklist = textElement("section", "card client-documents-card");
    checklist.dataset.noticeId = noticeId;
    const checklistHeading = textElement("div", "client-documents-heading");
    checklistHeading.append(
      textElement("h2", "client-card-heading", "Documents needed from you"),
      textElement("span", "client-documents-count", `${items.length} ${items.length === 1 ? "item" : "items"}`),
    );
    checklist.append(checklistHeading);
    const itemList = textElement("div", "client-document-list");
    items.sort((left, right) => {
      const order = { pending: 0, client_sent: 1, received: 2 };
      return (order[left.status] ?? 0) - (order[right.status] ?? 0);
    });
    if (!items.length) {
      itemList.append(textElement("p", "client-empty-documents", "Your CA has not requested any documents yet."));
    } else {
      items.forEach((item) => itemList.append(createClientDocument(notice, item)));
    }
    checklist.append(itemList);
    cards.append(checklist);
    return cards;
  }

  async function loadClientPortal() {
    const root = $("#client-portal");
    const loading = $("#client-loading");
    const errorBox = $("#client-error");
    const empty = $("#client-empty");
    const list = $("#client-notices");
    if (!root || !list) return;
    loading?.classList.remove("is-hidden");
    errorBox?.classList.add("is-hidden");
    empty?.classList.add("is-hidden");
    list.replaceChildren();
    try {
      const token = root.dataset.clientToken || "";
      const notices = await requestJson(`/api/public/c/${encodeURIComponent(token)}/notices`);
      loading?.classList.add("is-hidden");
      if (!notices.length) {
        empty?.classList.remove("is-hidden");
        return;
      }
      notices.forEach((notice) => list.append(createClientNotice(notice)));
    } catch (error) {
      loading?.classList.add("is-hidden");
      const errorMessage = $("#client-error-message");
      if (errorMessage) errorMessage.textContent = error.message || "Could not load your notices.";
      errorBox?.classList.remove("is-hidden");
    }
  }

  $("#client-retry")?.addEventListener("click", loadClientPortal);
  document.addEventListener("submit", async (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement) || !form.matches("[data-client-item]")) return;
    event.preventDefault();
    const row = form.closest(".client-document");
    const button = $('button[type="submit"]', form);
    const status = $(".client-document-status-chip", row);
    const note = form.elements.client_note.value;
    const clientToken = $("#client-portal")?.dataset.clientToken || "";
    if (button) button.disabled = true;
    if (row && row.dataset.itemStatus !== "client_sent") {
      row.dataset.itemStatus = "client_sent";
      row.classList.remove("client-document--pending");
      row.classList.add("client-document--sent");
    }
    if (status) {
      status.className = "client-document-status-chip client-document-status-chip--sent";
      status.textContent = "✓ You marked as sent";
    }
    if (button) button.textContent = "Saving…";
    try {
      await requestJson(
        `/api/public/c/${encodeURIComponent(clientToken)}/items/${form.dataset.clientItem}`,
        "POST",
        { status: "client_sent", client_note: note },
      );
      showToast("Thanks, your CA has been told.");
      await loadClientPortal();
    } catch (requestError) {
      await loadClientPortal();
      showToast(requestError.message || "Could not save your update.", true);
    }
  });

  $$(".amount-value[data-amount]").forEach((element) => {
    const formatted = formatAmount(element.dataset.amount);
    if (formatted) element.textContent = formatted;
  });
  initDashboard();
  if ($("#client-portal")) loadClientPortal();
})();
