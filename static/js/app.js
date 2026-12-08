function i18n(key, fallback = '') {
  if (window.I18N && Object.prototype.hasOwnProperty.call(window.I18N, key)) {
    return window.I18N[key];
  }
  return fallback || key;
}

// --- Automatic CSRF Protection for Forms & Fetch ---
function getCsrfToken() {
  const meta = document.querySelector('meta[name="csrf-token"]');
  return meta ? meta.getAttribute('content') : '';
}

(function setupCsrfAndOfflineResilience() {
  const origFetch = window.fetch;
  window.fetch = function (input, init = {}) {
    const method = (init.method || 'GET').toUpperCase();
    if (method !== 'GET' && method !== 'HEAD') {
      const headers = new Headers(init.headers || {});
      if (!headers.has('X-CSRFToken')) {
        headers.set('X-CSRFToken', getCsrfToken());
      }
      init = { ...init, headers };
    }
    return origFetch.call(this, input, init);
  };

  function injectFormCsrf(form) {
    if (!form || (form.method || '').toLowerCase() !== 'post') return;
    let input = form.querySelector('input[name="csrf_token"]');
    if (!input) {
      input = document.createElement('input');
      input.type = 'hidden';
      input.name = 'csrf_token';
      form.appendChild(input);
    }
    input.value = getCsrfToken();
  }

  document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('form').forEach(injectFormCsrf);
    document.addEventListener('submit', (e) => injectFormCsrf(e.target), true);

    // Offline / Weak Network Banner
    const banner = document.getElementById('offline-banner');
    const syncOnline = () => {
      if (!banner) return;
      if (navigator.onLine) banner.classList.add('hidden');
      else banner.classList.remove('hidden');
    };
    window.addEventListener('online', syncOnline);
    window.addEventListener('offline', syncOnline);
    syncOnline();

    // Register Service Worker for offline/weak-Wi-Fi caching
    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.register('/sw.js').catch(() => {});
    }
  });
})();

function formatRupiah(amount) {
  const num = Math.round(Number(amount) || 0);
  return 'Rp ' + num.toString().replace(/\B(?=(\d{3})+(?!\d))/g, '.');
}

function showToast(message, type = 'success') {
  const container = document.getElementById('toast-container');
  if (!container) return;

  const colors = {
    success: 'bg-[#191919] text-white border border-[#EB1700]',
    danger: 'bg-[#EB1700] text-white',
    warning: 'bg-[#FF3008] text-white',
    info: 'bg-[#FF3008] text-white',
  };

  const toast = document.createElement('div');
  toast.className = `${colors[type] || colors.info} px-4 py-2.5 rounded-full shadow-lg text-xs font-bold flex items-center gap-2 transition-all duration-300 opacity-0 translate-y-2 max-w-xs`;
  toast.innerHTML = `<span>${message}</span>`;
  container.appendChild(toast);

  requestAnimationFrame(() => {
    toast.classList.remove('opacity-0', 'translate-y-2');
  });

  setTimeout(() => {
    toast.classList.add('opacity-0', 'translate-y-2');
    setTimeout(() => toast.remove(), 300);
  }, 3000);
}

function updateCartBadges(totals, cart) {
  const qty = totals ? totals.total_qty : 0;
  const subtotal = totals ? totals.subtotal : 0;
  const stallName = cart && cart.stall_name ? cart.stall_name : '';

  document.querySelectorAll('[data-cart-count]').forEach((el) => {
    el.textContent = qty;
    if (qty > 0) {
      el.classList.remove('hidden');
    } else {
      el.classList.add('hidden');
    }
  });

  document.querySelectorAll('[data-cart-subtotal]').forEach((el) => {
    el.textContent = formatRupiah(subtotal);
  });

  const floatingBar = document.getElementById('floating-cart-bar');
  if (floatingBar) {
    if (qty > 0) {
      floatingBar.classList.remove('hidden');
      const link = floatingBar.querySelector('a');
      if (link && cart && cart.stall_id) {
        link.href = `/cart?tab=cart&merchant_id=${encodeURIComponent(cart.stall_id)}`;
      }
      const stallEl = floatingBar.querySelector('[data-floating-stall]');
      if (stallEl && stallName) stallEl.textContent = stallName;
    } else {
      floatingBar.classList.add('hidden');
    }
  }
}

// --- Group Order Helpers ---
async function toggleGroupMode(enabled, activeMember = null) {
  try {
    const payload = { group_mode: enabled };
    if (activeMember !== null) payload.active_member = activeMember;
    const res = await fetch('/api/cart/group', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (res.ok) {
      window.location.reload();
    }
  } catch (e) {
    showToast(i18n('network_error', 'Terjadi kesalahan jaringan.'), 'danger');
  }
}

async function setActiveGroupMember(memberName) {
  const trimmed = (memberName || '').trim();
  if (!trimmed) return;
  try {
    const res = await fetch('/api/cart/group', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ group_mode: true, active_member: trimmed }),
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      window.CANCHILL_GROUP_MODE = true;
      window.CANCHILL_ACTIVE_MEMBER = data.cart.active_member;
      document.querySelectorAll('[data-active-member-display]').forEach((el) => {
        el.textContent = data.cart.active_member;
      });
      showToast(`${i18n('member_updated', 'Nama pemesan aktif:')} ${data.cart.active_member}`, 'info');
    }
  } catch (e) {
    showToast(i18n('network_error', 'Terjadi kesalahan jaringan.'), 'danger');
  }
}

// --- Menu Item Modal & Cart Addition ---
let activeModalMenu = null;
let pendingCartPayload = null;

function openMenuModal(menuObj) {
  activeModalMenu = menuObj;
  const modal = document.getElementById('menu-modal');
  if (!modal) return;

  document.getElementById('modal-menu-img').src = menuObj.image_url;
  document.getElementById('modal-menu-name').textContent = menuObj.name;
  document.getElementById('modal-menu-desc').textContent = menuObj.description;
  document.getElementById('modal-menu-price').textContent = formatRupiah(menuObj.price);
  document.getElementById('modal-menu-stock').textContent = `${menuObj.stock} porsi`;
  const ratingEl = document.getElementById('modal-menu-rating');
  if (ratingEl) ratingEl.textContent = menuObj.rating || '4.8';
  const timeEl = document.getElementById('modal-menu-time');
  if (timeEl) timeEl.textContent = menuObj.delivery_time || '10-15 mnt';
  document.getElementById('modal-menu-qty').textContent = '1';
  document.getElementById('modal-menu-note').value = '';

  syncModalWishIcon();

  const memberInput = document.getElementById('modal-member-name');
  if (memberInput) {
    memberInput.value = window.CANCHILL_GROUP_MODE ? (window.CANCHILL_ACTIVE_MEMBER || '') : '';
  }

  const variantsWrap = document.getElementById('modal-variants-wrap');
  const variantsList = document.getElementById('modal-variants-list');
  variantsList.innerHTML = '';

  const variants = Array.isArray(menuObj.variants) ? menuObj.variants : [];
  if (variants.length > 0) {
    variantsWrap.classList.remove('hidden');
    variants.forEach((v, idx) => {
      const label = document.createElement('label');
      label.className = 'flex items-center justify-between px-3.5 py-2.5 rounded-xl border border-[#EBEBEB] bg-[#F7F7F7] cursor-pointer hover:border-[#FF3008] transition';
      label.innerHTML = `
        <span class="text-xs font-semibold text-[#191919]">${v}</span>
        <input type="radio" name="modal_variant" value="${v}" ${idx === 0 ? 'checked' : ''} class="w-4 h-4 accent-[#FF3008]">
      `;
      variantsList.appendChild(label);
    });
  } else {
    variantsWrap.classList.add('hidden');
  }

  updateModalTotalBtn();
  modal.classList.remove('hidden');
}

function syncModalWishIcon() {
  const btn = document.getElementById('modal-wish-btn');
  if (!btn || !activeModalMenu) return;
  try {
    const list = JSON.parse(localStorage.getItem('canchill_wishlist_v1') || '[]');
    const saved = list.some(x => Number(x.id) === Number(activeModalMenu.id));
    const svg = btn.querySelector('svg');
    btn.classList.toggle('text-[#FF3008]', saved);
    btn.classList.toggle('text-[#606060]', !saved);
    if (svg) svg.setAttribute('fill', saved ? 'currentColor' : 'none');
  } catch (e) {}
}

function toggleActiveModalWishlist() {
  if (!activeModalMenu) return;
  if (typeof toggleWishlistItem === 'function') {
    toggleWishlistItem({
      id: activeModalMenu.id,
      name: activeModalMenu.name,
      price: activeModalMenu.price,
      price_fmt: formatRupiah(activeModalMenu.price),
      stall: activeModalMenu.stall || 'Kantin Fasilkom UI',
      slug: activeModalMenu.slug || '',
      img: activeModalMenu.image_url,
    });
    syncModalWishIcon();
  }
}

function closeMenuModal() {
  const modal = document.getElementById('menu-modal');
  if (modal) modal.classList.add('hidden');
  activeModalMenu = null;
}

function stepModalQty(delta) {
  if (!activeModalMenu) return;
  const qtyEl = document.getElementById('modal-menu-qty');
  let current = parseInt(qtyEl.textContent, 10) || 1;
  current = Math.max(1, Math.min(activeModalMenu.stock, current + delta));
  qtyEl.textContent = current;
  updateModalTotalBtn();
}

function updateModalTotalBtn() {
  if (!activeModalMenu) return;
  const qty = parseInt(document.getElementById('modal-menu-qty').textContent, 10) || 1;
  const total = activeModalMenu.price * qty;
  document.getElementById('modal-add-total').textContent = formatRupiah(total);
}

async function submitModalToCart() {
  if (!activeModalMenu) return;
  const qty = parseInt(document.getElementById('modal-menu-qty').textContent, 10) || 1;
  const selectedVariantEl = document.querySelector('input[name="modal_variant"]:checked');
  const variant = selectedVariantEl ? selectedVariantEl.value : '';
  const note = document.getElementById('modal-menu-note').value.trim();
  const memberInput = document.getElementById('modal-member-name');
  const memberName = memberInput ? memberInput.value.trim() : '';

  await addToCartRequest({
    menu_id: activeModalMenu.id,
    quantity: qty,
    variant,
    note,
    member_name: memberName,
    replace_stall: false,
  });
}

async function quickAddToCart(menuId, defaultVariant = '') {
  const memberName = window.CANCHILL_GROUP_MODE ? (window.CANCHILL_ACTIVE_MEMBER || 'Saya') : '';
  await addToCartRequest({
    menu_id: menuId,
    quantity: 1,
    variant: defaultVariant,
    note: '',
    member_name: memberName,
    replace_stall: false,
  });
}

async function addToCartRequest(payload) {
  try {
    const res = await fetch('/api/cart/add', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await res.json();

    if (res.status === 409 && data.conflict) {
      pendingCartPayload = payload;
      document.getElementById('conflict-current-stall').textContent = data.current_stall_name;
      document.getElementById('conflict-new-stall').textContent = data.new_stall_name;
      document.getElementById('stall-conflict-modal').classList.remove('hidden');
      return;
    }

    if (!res.ok) {
      showToast(data.error || i18n('cart_add_error', 'Gagal menambahkan ke keranjang.'), 'danger');
      return;
    }

    if (data.cart && data.cart.group_mode) {
      window.CANCHILL_GROUP_MODE = true;
      window.CANCHILL_ACTIVE_MEMBER = data.cart.active_member;
    }

    updateCartBadges(data.totals, data.cart);
    closeMenuModal();
    showToast(i18n('added_to_cart', 'Ditambahkan ke keranjang!'), 'success');
  } catch (err) {
    showToast(i18n('network_error', 'Terjadi kesalahan jaringan.'), 'danger');
  }
}

function closeConflictModal() {
  document.getElementById('stall-conflict-modal').classList.add('hidden');
  pendingCartPayload = null;
}

async function confirmReplaceStall() {
  if (!pendingCartPayload) return;
  const payload = { ...pendingCartPayload, replace_stall: true };
  closeConflictModal();
  await addToCartRequest(payload);
}

async function updateCartItemQty(key, newQty) {
  try {
    const res = await fetch('/api/cart/update', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ key, quantity: newQty }),
    });
    const data = await res.json();
    if (!res.ok) {
      showToast(data.error || i18n('cart_update_error', 'Gagal memperbarui jumlah.'), 'danger');
      return;
    }
    window.location.reload();
  } catch (err) {
    showToast(i18n('cart_update_error', 'Gagal memperbarui keranjang.'), 'danger');
  }
}

async function switchFulfillment(method) {
  try {
    const res = await fetch('/api/cart/fulfillment', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ fulfillment_method: method }),
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      window.location.reload();
    }
  } catch (err) {
    showToast(i18n('network_error', 'Gagal mengubah metode pengambilan.'), 'danger');
  }
}
