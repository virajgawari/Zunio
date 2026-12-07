/**
 * ZeroLeak 1-Line Embeddable Booking & Price Assistant Widget (Task 5.2)
 * Usage:
 *   <script src="https://yourapp.com/widget.js" data-business="smilecare-dental" async></script>
 */
(function () {
  if (typeof window === "undefined" || typeof document === "undefined") return;
  if (document.getElementById("zeroleak-widget-root")) return;

  var scriptEl =
    document.currentScript ||
    document.querySelector('script[data-business][src*="widget.js"]');
  if (!scriptEl) return;

  var slug = (scriptEl.getAttribute("data-business") || "").trim().toLowerCase();
  if (!slug) {
    console.warn("[ZeroLeak] Missing data-business attribute on widget.js script tag.");
    return;
  }

  var originAttr = (scriptEl.getAttribute("data-origin") || "").trim();
  var widgetOrigin = originAttr;
  if (!widgetOrigin) {
    try {
      widgetOrigin = new URL(scriptEl.src).origin;
    } catch (_err) {
      widgetOrigin = window.location.origin;
    }
  }
  widgetOrigin = widgetOrigin.replace(/\/+$/, "");

  var position =
    (scriptEl.getAttribute("data-position") || "right").trim().toLowerCase() === "left"
      ? "left"
      : "right";

  var isOpen = false;

  // Inject focus-visible style once
  if (!document.getElementById("zeroleak-widget-styles") && document.head) {
    var styleEl = document.createElement("style");
    styleEl.id = "zeroleak-widget-styles";
    styleEl.textContent =
      "#zeroleak-widget-root button:focus-visible { outline: 2px solid #1B4332; outline-offset: 2px; }";
    document.head.appendChild(styleEl);
  }

  // Floating container
  var container = document.createElement("div");
  container.id = "zeroleak-widget-root";
  container.style.position = "fixed";
  container.style.bottom = "20px";
  container.style[position] = "20px";
  container.style.zIndex = "2147483000";
  container.style.fontFamily =
    '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif';

  // Isolated iframe panel
  var frameWrap = document.createElement("div");
  frameWrap.id = "zeroleak-widget-dialog";
  frameWrap.setAttribute("role", "dialog");
  frameWrap.setAttribute("aria-label", "ZeroLeak Booking Assistant");
  frameWrap.setAttribute("aria-hidden", "true");
  frameWrap.tabIndex = -1;
  frameWrap.style.display = "none";
  frameWrap.style.position = "fixed";
  frameWrap.style.borderRadius = "16px";
  frameWrap.style.overflow = "hidden";
  frameWrap.style.border = "1px solid #E6DFD5";
  frameWrap.style.boxShadow = "0 20px 45px rgba(31, 28, 24, 0.16)";
  frameWrap.style.background = "#FFFFFF";
  frameWrap.style.zIndex = "2147483001";

  var loader = document.createElement("div");
  loader.textContent = "Loading assistant…";
  loader.style.position = "absolute";
  loader.style.inset = "0";
  loader.style.display = "flex";
  loader.style.alignItems = "center";
  loader.style.justifyContent = "center";
  loader.style.background = "#F6F3EE";
  loader.style.color = "#6B645C";
  loader.style.fontSize = "13px";
  loader.style.pointerEvents = "none";
  frameWrap.appendChild(loader);

  var iframe = document.createElement("iframe");
  iframe.title = "ZeroLeak Booking Assistant";
  iframe.style.position = "relative";
  iframe.style.width = "100%";
  iframe.style.height = "100%";
  iframe.style.border = "0";
  iframe.style.display = "block";
  iframe.setAttribute("loading", "lazy");
  iframe.addEventListener("load", function () {
    loader.style.display = "none";
  });
  frameWrap.appendChild(iframe);

  // Floating launcher button
  var button = document.createElement("button");
  button.type = "button";
  button.setAttribute("aria-label", "Open booking chat");
  button.setAttribute("aria-expanded", "false");
  button.setAttribute("aria-controls", "zeroleak-widget-dialog");
  button.style.display = "inline-flex";
  button.style.alignItems = "center";
  button.style.gap = "8px";
  button.style.height = "48px";
  button.style.padding = "0 18px";
  button.style.borderRadius = "9999px";
  button.style.border = "1px solid #143326";
  button.style.background = "#1B4332";
  button.style.color = "#FFFFFF";
  button.style.fontSize = "13px";
  button.style.fontWeight = "600";
  button.style.cursor = "pointer";
  button.style.boxShadow = "0 10px 25px rgba(27, 67, 50, 0.25)";

  function renderButtonLabel(open) {
    button.setAttribute("aria-label", open ? "Close booking chat" : "Open booking chat");
    button.innerHTML =
      '<span style="display:inline-block;width:8px;height:8px;border-radius:9999px;background:#A7F3D0;"></span>' +
      "<span>" +
      (open ? "Close chat" : "Chat &amp; Book") +
      "</span>";
  }
  renderButtonLabel(false);

  function updateLayout() {
    if (window.innerWidth < 440) {
      frameWrap.style.left = "12px";
      frameWrap.style.right = "12px";
      frameWrap.style.width = "auto";
      frameWrap.style.maxWidth = "none";
      frameWrap.style.bottom = "76px";
      frameWrap.style.height = "calc(100dvh - 92px)";
      frameWrap.style.maxHeight = "calc(100dvh - 92px)";
    } else {
      frameWrap.style[position] = "20px";
      frameWrap.style[position === "right" ? "left" : "right"] = "auto";
      frameWrap.style.width = "380px";
      frameWrap.style.maxWidth = "calc(100vw - 40px)";
      frameWrap.style.bottom = "84px";
      frameWrap.style.height = "600px";
      frameWrap.style.maxHeight = "calc(100dvh - 110px)";
    }
  }
  updateLayout();
  window.addEventListener("resize", updateLayout);

  function setOpen(next) {
    isOpen = next;
    if (isOpen) {
      if (!iframe.src) {
        loader.style.display = "flex";
        iframe.src = widgetOrigin + "/embed/" + encodeURIComponent(slug);
      }
      frameWrap.style.display = "block";
      frameWrap.setAttribute("aria-hidden", "false");
      button.setAttribute("aria-expanded", "true");
      renderButtonLabel(true);
      frameWrap.focus();
    } else {
      frameWrap.style.display = "none";
      frameWrap.setAttribute("aria-hidden", "true");
      button.setAttribute("aria-expanded", "false");
      renderButtonLabel(false);
      button.focus();
    }
  }

  button.addEventListener("click", function () {
    setOpen(!isOpen);
  });

  window.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && isOpen) {
      setOpen(false);
    }
  });

  // Origin-checked postMessage handler for close events from /embed/[slug]
  window.addEventListener("message", function (event) {
    if (event.origin !== widgetOrigin) return;
    if (!event.data || typeof event.data !== "object") return;
    if (event.data.type === "zeroleak:close") {
      setOpen(false);
    }
  });

  container.appendChild(frameWrap);
  container.appendChild(button);

  function mount() {
    if (document.body && !document.getElementById("zeroleak-widget-root")) {
      document.body.appendChild(container);
    }
  }

  if (document.body) {
    mount();
  } else {
    document.addEventListener("DOMContentLoaded", mount, { once: true });
  }
})();
