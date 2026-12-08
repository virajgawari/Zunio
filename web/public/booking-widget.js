/**
 * ZeroLeak Drop-In Website Booking Widget
 * Usage:
 *   <div data-zeroleak-booking></div>
 *   <script src="https://yourapp.com/booking-widget.js" data-key="zl_pk_..." async></script>
 * (If no [data-zeroleak-booking] element exists, renders a floating "Book Now" button + modal.)
 */
(function () {
  if (typeof window === "undefined" || typeof document === "undefined") return;
  if (window.__zeroleakBookingMounted) return;
  window.__zeroleakBookingMounted = true;

  var scriptEl =
    document.currentScript ||
    document.querySelector('script[data-key][src*="booking-widget.js"]');
  if (!scriptEl) return;

  var pubKey = (scriptEl.getAttribute("data-key") || "").trim();
  if (!pubKey) {
    console.warn("[ZeroLeak] Missing data-key attribute on booking-widget.js");
    return;
  }

  var apiOrigin = (scriptEl.getAttribute("data-origin") || "").trim();
  if (!apiOrigin) {
    try {
      apiOrigin = new URL(scriptEl.src).origin;
    } catch (_err) {
      apiOrigin = window.location.origin;
    }
  }
  apiOrigin = apiOrigin.replace(/\/+$/, "");

  var CARD_STYLE =
    "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;border:1px solid #E6DFD5;border-radius:18px;background:#ffffff;padding:20px;max-width:420px;color:#1F1C18;box-shadow:0 12px 32px -12px rgba(31,28,24,0.14),0 1px 3px rgba(31,28,24,0.05);box-sizing:border-box;";
  var INPUT_STYLE =
    "height:42px;width:100%;box-sizing:border-box;border:1px solid #E2D9CE;border-radius:11px;background:#FCFBF9;padding:0 12px;font-size:13px;color:#1F1C18;outline:none;";
  var BTN_STYLE =
    "height:42px;width:100%;border:0;border-radius:11px;background:#1B4332;color:#ffffff;font-size:13px;font-weight:600;cursor:pointer;letter-spacing:0.01em;box-shadow:0 2px 6px rgba(27,67,50,0.2);";

  function apiFetch(path, opts) {
    var headers = Object.assign(
      { "X-ZeroLeak-Key": pubKey, "Content-Type": "application/json" },
      (opts && opts.headers) || {}
    );
    return fetch(apiOrigin + path, Object.assign({}, opts || {}, { headers: headers })).then(
      function (res) {
        return res
          .json()
          .catch(function () {
            return {};
          })
          .then(function (data) {
            if (!res.ok) {
              throw new Error(data.detail || "Request failed (" + res.status + ")");
            }
            return data;
          });
      }
    );
  }

  function esc(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatSlot(iso, tz) {
    try {
      return new Date(iso).toLocaleString(undefined, {
        timeZone: tz || undefined,
        weekday: "short",
        month: "short",
        day: "numeric",
        hour: "numeric",
        minute: "2-digit",
      });
    } catch (_e) {
      return iso;
    }
  }

  function renderBookingCard(mountEl) {
    mountEl.innerHTML =
      '<div style="' + CARD_STYLE + '">' +
      '<div style="font-size:13px;color:#6B645C;">Loading booking options…</div></div>';

    apiFetch("/api/v1/booking/config")
      .then(function (cfg) {
        if (!cfg.booking_enabled) {
          mountEl.innerHTML =
            '<div style="' + CARD_STYLE + '">' +
            '<strong style="font-size:15px;">' + esc(cfg.business_name) + "</strong>" +
            '<p style="font-size:13px;color:#6B645C;margin:8px 0 14px;line-height:1.45;">Online booking is unavailable. Ask our assistant on ZeroLeak.</p>' +
            '<a href="' + esc(cfg.more_info_url) + '" target="_blank" rel="noopener" style="display:inline-block;background:#1B4332;color:#fff;padding:10px 16px;border-radius:11px;text-decoration:none;font-size:13px;font-weight:600;">Open on ZeroLeak →</a></div>';
          return;
        }

        if (cfg.booking_mode === "token_queue") {
          renderTokenForm(mountEl, cfg);
        } else {
          renderSlotForm(mountEl, cfg);
        }
      })
      .catch(function (err) {
        mountEl.innerHTML =
          '<div style="font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;border:1px solid #F2D0C4;border-radius:16px;background:#FDF2EE;padding:14px 16px;max-width:420px;font-size:12px;color:#9E3F1E;">' +
          esc(err.message) +
          "</div>";
      });
  }

  function renderTokenForm(mountEl, cfg) {
    var q = cfg.queue_summary || {};
    var sessions = q.sessions || [];
    var sessionOptions = sessions
      .map(function (s) {
        return (
          '<option value="' +
          esc(s.key) +
          '"' +
          (s.key === q.session_key ? " selected" : "") +
          ">" +
          esc(s.label) +
          " (" +
          esc(s.start) +
          "–" +
          esc(s.end) +
          ")</option>"
        );
      })
      .join("");

    mountEl.innerHTML =
      '<div style="' + CARD_STYLE + '">' +
      '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">' +
      '<div><strong style="font-size:15px;display:block;">' + esc(cfg.business_name) + "</strong>" +
      '<span style="font-size:11px;color:#6B645C;">Walk-in &amp; live queue token</span></div>' +
      '<span style="font-size:11px;background:#E8F3EC;color:#1B4332;padding:4px 10px;border-radius:999px;font-weight:600;white-space:nowrap;">Live Queue</span>' +
      "</div>" +
      '<div style="margin:12px 0;padding:10px 12px;border-radius:12px;border:1px solid #EFE9E0;background:#FAF8F5;font-size:12px;color:#575049;">' +
      "Now Serving: <strong style='color:#1F1C18;'>" + (q.now_serving_number ? "#" + q.now_serving_number : "—") + "</strong>" +
      " · Waiting: <strong style='color:#1F1C18;'>" + esc(q.waiting_count || 0) + "</strong>" +
      " · Est. wait: <strong style='color:#1F1C18;'>" + esc(q.est_wait_minutes || 0) + " min</strong>" +
      "</div>" +
      (q.queue_paused
        ? '<p style="font-size:12px;color:#9E3F1E;margin:8px 0;">Token requests are currently paused.</p>'
        : '<form data-zl-form style="display:flex;flex-direction:column;gap:9px;">' +
          (sessions.length > 1
            ? '<select name="session_key" style="' + INPUT_STYLE + '">' +
              sessionOptions +
              "</select>"
            : "") +
          '<input name="customer_name" required placeholder="Your full name" style="' + INPUT_STYLE + '" />' +
          '<input name="customer_phone" required placeholder="10-digit mobile number" style="' + INPUT_STYLE + '" />' +
          '<button type="submit" style="' + BTN_STYLE + '">Request Token</button>' +
          '<div data-zl-err style="font-size:12px;color:#9E3F1E;display:none;"></div>' +
          "</form>") +
      '<div style="margin-top:14px;padding-top:12px;border-top:1px solid #EFE9E0;display:flex;justify-content:space-between;align-items:center;font-size:11px;">' +
      '<a href="' + esc(cfg.queue_url) + '" target="_blank" rel="noopener" style="color:#1B4332;font-weight:600;text-decoration:none;">Live queue details →</a>' +
      '<a href="' + esc(cfg.chat_url) + '" target="_blank" rel="noopener" style="color:#6B645C;text-decoration:none;">Ask AI / More info</a>' +
      "</div></div>";

    var form = mountEl.querySelector("[data-zl-form]");
    if (!form) return;
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var errEl = mountEl.querySelector("[data-zl-err]");
      var btn = form.querySelector("button[type=submit]");
      errEl.style.display = "none";
      btn.disabled = true;
      btn.textContent = "Requesting…";
      var body = {
        customer_name: form.customer_name.value.trim(),
        customer_phone: form.customer_phone.value.trim(),
        session_key: form.session_key ? form.session_key.value : q.session_key,
      };
      apiFetch("/api/v1/booking/tokens", { method: "POST", body: JSON.stringify(body) })
        .then(function (res) {
          mountEl.innerHTML =
            '<div style="font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',Roboto,sans-serif;border:1px solid #CBE4D4;border-radius:18px;background:#F2F9F5;padding:20px;max-width:420px;color:#1F1C18;box-shadow:0 12px 32px -12px rgba(27,67,50,0.14);">' +
            '<div style="display:flex;align-items:center;gap:8px;"><span style="display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;border-radius:999px;background:#1B4332;color:#fff;font-size:12px;font-weight:700;">✓</span><strong style="font-size:15px;color:#1B4332;">Token Request Received</strong></div>' +
            '<p style="font-size:13px;margin:10px 0 14px;color:#575049;line-height:1.45;">' +
            (res.token_number ? "Your token is <strong>#" + esc(res.token_number) + "</strong>. " : "Reception will assign your token shortly. ") +
            "Track live position &amp; updates on ZeroLeak.</p>" +
            '<a href="' + esc(res.more_info_url) + '" target="_blank" rel="noopener" style="display:inline-block;background:#1B4332;color:#fff;padding:10px 16px;border-radius:11px;text-decoration:none;font-size:13px;font-weight:600;">View Live Status on ZeroLeak →</a>' +
            "</div>";
        })
        .catch(function (err) {
          errEl.textContent = err.message;
          errEl.style.display = "block";
          btn.disabled = false;
          btn.textContent = "Request Token";
        });
    });
  }

  function renderSlotForm(mountEl, cfg) {
    var services = cfg.services || [];
    var serviceSelect = services.length
      ? '<select name="service_name" style="' + INPUT_STYLE + '">' +
        services
          .map(function (s) {
            return '<option value="' + esc(s.service_keyword) + '">' + esc(s.service_keyword) + " (" + esc(s.duration_minutes) + " min)</option>";
          })
          .join("") +
        "</select>"
      : '<input name="service_name" placeholder="Service (optional)" style="' + INPUT_STYLE + '" />';

    mountEl.innerHTML =
      '<div style="' + CARD_STYLE + '">' +
      '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">' +
      '<div><strong style="font-size:15px;display:block;">Book at ' + esc(cfg.business_name) + "</strong>" +
      '<span style="font-size:11px;color:#6B645C;">Instant slot confirmation</span></div>' +
      '<span style="font-size:11px;background:#E8F3EC;color:#1B4332;padding:4px 10px;border-radius:999px;font-weight:600;">ZeroLeak</span>' +
      "</div>" +
      '<form data-zl-slot-form style="margin-top:14px;display:flex;flex-direction:column;gap:9px;">' +
      serviceSelect +
      '<select name="start_iso" required style="' + INPUT_STYLE + '"><option value="">Loading available times…</option></select>' +
      '<input name="customer_name" required placeholder="Your full name" style="' + INPUT_STYLE + '" />' +
      '<input name="customer_phone" required placeholder="10-digit mobile number" style="' + INPUT_STYLE + '" />' +
      '<button type="submit" style="' + BTN_STYLE + '">Confirm Booking</button>' +
      '<div data-zl-err style="font-size:12px;color:#9E3F1E;display:none;"></div>' +
      "</form>" +
      '<div style="margin-top:14px;padding-top:12px;border-top:1px solid #EFE9E0;display:flex;justify-content:space-between;align-items:center;font-size:11px;">' +
      '<span style="color:#8A8177;">Powered by ZeroLeak</span>' +
      '<a href="' + esc(cfg.chat_url) + '" target="_blank" rel="noopener" style="color:#1B4332;font-weight:600;text-decoration:none;">Prices, FAQs &amp; AI Chat on ZeroLeak →</a>' +
      "</div></div>";

    var form = mountEl.querySelector("[data-zl-slot-form]");
    var slotSelect = form.querySelector('select[name="start_iso"]');
    function loadSlots(svc) {
      var qs = svc ? "?service=" + encodeURIComponent(svc) : "";
      apiFetch("/api/v1/booking/slots" + qs)
        .then(function (res) {
          var list = res.slots || [];
          if (!list.length) {
            slotSelect.innerHTML = '<option value="">No open slots found</option>';
            return;
          }
          slotSelect.innerHTML = list
            .map(function (s) {
              return '<option value="' + esc(s.start_iso) + '">' + esc(formatSlot(s.start_iso, res.timezone)) + "</option>";
            })
            .join("");
        })
        .catch(function () {
          slotSelect.innerHTML = '<option value="">Could not load slots</option>';
        });
    }
    loadSlots(services.length ? services[0].service_keyword : "");
    if (services.length) {
      form.service_name.addEventListener("change", function () {
        loadSlots(form.service_name.value);
      });
    }

    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var errEl = mountEl.querySelector("[data-zl-err]");
      var btn = form.querySelector("button[type=submit]");
      errEl.style.display = "none";
      btn.disabled = true;
      btn.textContent = "Booking…";
      var body = {
        customer_name: form.customer_name.value.trim(),
        customer_phone: form.customer_phone.value.trim(),
        start_iso: form.start_iso.value,
        service_name: form.service_name ? form.service_name.value.trim() : "Appointment",
      };
      apiFetch("/api/v1/booking/appointments", { method: "POST", body: JSON.stringify(body) })
        .then(function (res) {
          mountEl.innerHTML =
            '<div style="font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',Roboto,sans-serif;border:1px solid #CBE4D4;border-radius:18px;background:#F2F9F5;padding:20px;max-width:420px;color:#1F1C18;box-shadow:0 12px 32px -12px rgba(27,67,50,0.14);">' +
            '<div style="display:flex;align-items:center;gap:8px;"><span style="display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;border-radius:999px;background:#1B4332;color:#fff;font-size:12px;font-weight:700;">✓</span><strong style="font-size:15px;color:#1B4332;">Booking Confirmed</strong></div>' +
            '<p style="font-size:13px;margin:10px 0 14px;color:#575049;line-height:1.45;">' +
            esc(res.service_name) + " · " + esc(formatSlot(res.start_time, cfg.timezone)) +
            "</p>" +
            '<a href="' + esc(res.more_info_url) + '" target="_blank" rel="noopener" style="display:inline-block;background:#1B4332;color:#fff;padding:10px 16px;border-radius:11px;text-decoration:none;font-size:13px;font-weight:600;">More Info &amp; Chat on ZeroLeak →</a>' +
            "</div>";
        })
        .catch(function (err) {
          errEl.textContent = err.message;
          errEl.style.display = "block";
          btn.disabled = false;
          btn.textContent = "Confirm Booking";
        });
    });
  }

  function init() {
    var inlineMount = document.querySelector("[data-zeroleak-booking]");
    if (inlineMount) {
      renderBookingCard(inlineMount);
      return;
    }
    var wrap = document.createElement("div");
    wrap.style.position = "fixed";
    wrap.style.bottom = "20px";
    wrap.style.right = "20px";
    wrap.style.zIndex = "2147483000";

    var panel = document.createElement("div");
    panel.style.display = "none";
    panel.style.marginBottom = "10px";

    var btn = document.createElement("button");
    btn.type = "button";
    btn.textContent = "Book Now";
    btn.style.height = "46px";
    btn.style.padding = "0 20px";
    btn.style.borderRadius = "9999px";
    btn.style.border = "0";
    btn.style.background = "#1B4332";
    btn.style.color = "#fff";
    btn.style.fontSize = "13px";
    btn.style.fontWeight = "600";
    btn.style.cursor = "pointer";
    btn.style.boxShadow = "0 10px 25px rgba(27,67,50,0.28)";

    var loaded = false;
    btn.addEventListener("click", function () {
      var open = panel.style.display === "block";
      panel.style.display = open ? "none" : "block";
      btn.textContent = open ? "Book Now" : "Close";
      if (!open && !loaded) {
        loaded = true;
        renderBookingCard(panel);
      }
    });

    wrap.appendChild(panel);
    wrap.appendChild(btn);
    document.body.appendChild(wrap);
  }

  if (document.body) {
    init();
  } else {
    document.addEventListener("DOMContentLoaded", init, { once: true });
  }
})();
