/**
 * ZeroLeak 1-Line Embeddable Booking & Price Assistant Widget (Task 5.2)
 * Usage:
 *   <script src="https://yourapp.com/widget.js" data-business="smilecare-dental" async></script>
 */
(function () {
  if (typeof window === "undefined" || typeof document === "undefined") return;
  if (window.__ZEROLEAK_WIDGET_LOADED__) return;
  window.__ZEROLEAK_WIDGET_LOADED__ = true;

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
  frameWrap.style.display = "none";
  frameWrap.style.position = "fixed";
  frameWrap.style.bottom = "84px";
  frameWrap.style[position] = "20px";
  frameWrap.style.width = "380px";
  frameWrap.style.maxWidth = "calc(100vw - 24px)";
  frameWrap.style.height = "600px";
  frameWrap.style.maxHeight = "calc(100vh - 110px)";
  frameWrap.style.borderRadius = "16px";
  frameWrap.style.overflow = "hidden";
  frameWrap.style.border = "1px solid #E5E7EB";
  frameWrap.style.boxShadow = "0 20px 45px rgba(17, 24, 39, 0.16)";
  frameWrap.style.background = "#FFFFFF";
  frameWrap.style.zIndex = "2147483001";

  var iframe = document.createElement("iframe");
  iframe.title = "ZeroLeak Booking Assistant";
  iframe.style.width = "100%";
  iframe.style.height = "100%";
  iframe.style.border = "0";
  iframe.style.display = "block";
  iframe.setAttribute("loading", "lazy");
  frameWrap.appendChild(iframe);

  // Floating launcher button
  var button = document.createElement("button");
  button.type = "button";
  button.setAttribute("aria-label", "Open booking chat");
  button.style.display = "inline-flex";
  button.style.alignItems = "center";
  button.style.gap = "8px";
  button.style.height = "48px";
  button.style.padding = "0 18px";
  button.style.borderRadius = "9999px";
  button.style.border = "1px solid #1F2937";
  button.style.background = "#111827";
  button.style.color = "#FFFFFF";
  button.style.fontSize = "13px";
  button.style.fontWeight = "600";
  button.style.cursor = "pointer";
  button.style.boxShadow = "0 10px 25px rgba(17, 24, 39, 0.22)";
  button.innerHTML =
    '<span style="display:inline-block;width:8px;height:8px;border-radius:9999px;background:#10B981;"></span>' +
    "<span>Chat &amp; Book</span>";

  function setOpen(next) {
    isOpen = next;
    if (isOpen) {
      if (!iframe.src) {
        iframe.src = widgetOrigin + "/embed/" + encodeURIComponent(slug);
      }
      frameWrap.style.display = "block";
      button.setAttribute("aria-expanded", "true");
    } else {
      frameWrap.style.display = "none";
      button.setAttribute("aria-expanded", "false");
    }
  }

  button.addEventListener("click", function () {
    setOpen(!isOpen);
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
  document.body.appendChild(container);
})();
