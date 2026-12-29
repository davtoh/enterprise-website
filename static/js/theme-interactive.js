/**
 * theme-interactive.js
 * Lightweight, zero-dependency compatibility shim for shared Bootstrap 5
 * data-bs-* attributes (modal, dropdown, collapse, alert) in themes that do
 * not load Bootstrap JS (tailwind, minimal).
 */
(function () {
  'use strict';

  const modalStack = [];
  let backdropEl = null;

  function resolveTarget(trigger) {
    const selector = trigger.getAttribute('data-bs-target') || trigger.getAttribute('href');
    if (!selector || selector === '#') {
      return null;
    }
    try {
      return document.querySelector(selector);
    } catch (_err) {
      return null;
    }
  }

  function dispatchBsEvent(target, name, relatedTarget, cancelable) {
    const evt = new CustomEvent(name, { bubbles: true, cancelable: Boolean(cancelable) });
    if (relatedTarget !== undefined) {
      Object.defineProperty(evt, 'relatedTarget', { value: relatedTarget, enumerable: true });
    }
    return target.dispatchEvent(evt);
  }

  function ensureBackdrop() {
    if (!backdropEl || !backdropEl.isConnected) {
      backdropEl = document.createElement('div');
      backdropEl.className = 'modal-backdrop fade show';
      document.body.appendChild(backdropEl);
    }
    return backdropEl;
  }

  function cleanupBackdrop() {
    if (modalStack.length === 0 && backdropEl && backdropEl.isConnected) {
      backdropEl.remove();
      backdropEl = null;
    }
  }

  function focusModal(modal) {
    const focusTarget = modal.querySelector('[autofocus], button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled])');
    if (focusTarget && typeof focusTarget.focus === 'function') {
      focusTarget.focus({ preventScroll: true });
    }
  }

  function openModal(modal, trigger) {
    if (!modal || modal.classList.contains('show')) {
      return;
    }
    const allowed = dispatchBsEvent(modal, 'show.bs.modal', trigger || null, true);
    if (!allowed) {
      return;
    }
    modal._tiInvoker = trigger || document.activeElement;
    ensureBackdrop();
    modal.classList.add('show');
    modal.removeAttribute('aria-hidden');
    modal.setAttribute('aria-modal', 'true');
    if (!modal.hasAttribute('role')) {
      modal.setAttribute('role', 'dialog');
    }
    modalStack.push(modal);
    focusModal(modal);
    dispatchBsEvent(modal, 'shown.bs.modal', trigger || null, false);
  }

  function closeModal(modal) {
    if (!modal || !modal.classList.contains('show')) {
      return;
    }
    const allowed = dispatchBsEvent(modal, 'hide.bs.modal', null, true);
    if (!allowed) {
      return;
    }
    modal.classList.remove('show');
    modal.setAttribute('aria-hidden', 'true');
    modal.removeAttribute('aria-modal');
    const idx = modalStack.indexOf(modal);
    if (idx >= 0) {
      modalStack.splice(idx, 1);
    }
    cleanupBackdrop();
    const invoker = modal._tiInvoker;
    modal._tiInvoker = null;
    if (invoker && typeof invoker.focus === 'function' && invoker.isConnected) {
      invoker.focus({ preventScroll: true });
    }
    dispatchBsEvent(modal, 'hidden.bs.modal', null, false);
  }

  function closeAllDropdowns(exceptMenu) {
    document.querySelectorAll('.dropdown-menu.show').forEach(function (menu) {
      if (menu !== exceptMenu) {
        menu.classList.remove('show');
        const owner = menu.parentElement;
        const btn = owner ? owner.querySelector('[data-bs-toggle="dropdown"]') : null;
        if (btn) {
          btn.setAttribute('aria-expanded', 'false');
        }
      }
    });
  }

  function toggleDropdown(trigger) {
    const parent = trigger.parentElement;
    const menu = parent ? parent.querySelector('.dropdown-menu') : null;
    if (!menu) {
      return;
    }
    const willOpen = !menu.classList.contains('show');
    closeAllDropdowns(willOpen ? menu : null);
    menu.classList.toggle('show', willOpen);
    trigger.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
  }

  function toggleCollapse(trigger) {
    const target = resolveTarget(trigger);
    if (!target) {
      return;
    }
    const willOpen = !target.classList.contains('show');
    target.classList.toggle('show', willOpen);
    if (willOpen) {
      target.style.visibility = 'visible';
    } else {
      target.style.removeProperty('visibility');
    }
    const selector = trigger.getAttribute('data-bs-target') || trigger.getAttribute('href');
    if (selector) {
      document.querySelectorAll('[data-bs-toggle="collapse"]').forEach(function (el) {
        const elSel = el.getAttribute('data-bs-target') || el.getAttribute('href');
        if (elSel === selector) {
          el.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
        }
      });
    }
  }

  function dismissAlert(trigger) {
    const alert = trigger.closest('.alert');
    if (alert) {
      alert.remove();
    }
  }

  document.addEventListener('click', function (evt) {
    const modalTrigger = evt.target.closest('[data-bs-toggle="modal"]');
    if (modalTrigger) {
      evt.preventDefault();
      openModal(resolveTarget(modalTrigger), modalTrigger);
      return;
    }

    const modalDismiss = evt.target.closest('[data-bs-dismiss="modal"]');
    if (modalDismiss) {
      closeModal(modalDismiss.closest('.modal'));
      return;
    }

    const alertDismiss = evt.target.closest('[data-bs-dismiss="alert"]');
    if (alertDismiss) {
      dismissAlert(alertDismiss);
      return;
    }

    const collapseTrigger = evt.target.closest('[data-bs-toggle="collapse"]');
    if (collapseTrigger) {
      evt.preventDefault();
      toggleCollapse(collapseTrigger);
      return;
    }

    const dropdownTrigger = evt.target.closest('[data-bs-toggle="dropdown"]');
    if (dropdownTrigger) {
      evt.preventDefault();
      toggleDropdown(dropdownTrigger);
      return;
    }

    if (evt.target.classList.contains('modal') && evt.target.classList.contains('show')) {
      if (evt.target.getAttribute('data-bs-backdrop') !== 'static') {
        closeModal(evt.target);
      }
      return;
    }

    if (!evt.target.closest('.dropdown-menu')) {
      closeAllDropdowns(null);
    }
  });

  document.addEventListener('keydown', function (evt) {
    if (evt.key !== 'Escape') {
      return;
    }
    if (modalStack.length > 0) {
      const topModal = modalStack[modalStack.length - 1];
      if (topModal.getAttribute('data-bs-keyboard') !== 'false') {
        closeModal(topModal);
      }
      return;
    }
    closeAllDropdowns(null);
  });
})();
