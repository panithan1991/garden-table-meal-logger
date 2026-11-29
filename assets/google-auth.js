// The proof for this sign-in stays in this browser tab across the Google redirect.
export default function ({parentElement, data, setTriggerValue}) {
  const button = parentElement.querySelector("[data-google-login]");
  const status = parentElement.querySelector("[role=status]");
  const help = parentElement.querySelector("[data-browser-help]");
  const urlField = parentElement.querySelector("[data-browser-url]");
  const copyStatus = parentElement.querySelector("[data-copy-status]");
  const key = "garden-table.pkce." + new URL(data.project).hostname;
  const announce = (message) => { status.textContent = message; };
  const showBrowserHelp = (message) => {
    announce(message);
    help.open = true;
  };
  const browserLink = new URL(location.origin);
  // เปิดหน้าแอปโดยตรง เพื่อเริ่มล็อกอินในแท็บของเบราว์เซอร์ที่ผู้ใช้เลือก
  browserLink.pathname = location.pathname;
  browserLink.searchParams.set("signin", "1");
  urlField.value = browserLink.href;
  const copy = parentElement.querySelector("[data-copy-link]");
  copy.onclick = async () => {
    try {
      await navigator.clipboard.writeText(urlField.value);
      copyStatus.textContent = "คัดลอกแล้ว นำลิงก์ไปวางใน Chrome หรือ Safari";
    } catch {
      urlField.focus();
      urlField.select();
      copyStatus.textContent = "แตะค้างที่ลิงก์แล้วเลือกคัดลอก";
    }
  };
  if (data.callback) {
    button.hidden = true;
    help.hidden = true;
    if (parentElement.querySelector("[data-handled]")) return;
    status.dataset.handled = "true";
    try {
      const item = JSON.parse(sessionStorage.getItem(key) || "null");
      sessionStorage.removeItem(key);
      if (!item || typeof item.verifier !== "string" || !Number.isFinite(item.time)
          || Date.now() - item.time > 600000 || item.time > Date.now() + 1000) {
        setTriggerValue("proof", "expired");
        return;
      }
      announce("กำลังยืนยันบัญชี Google…");
      setTriggerValue("proof", item.verifier);
    } catch {
      setTriggerValue("proof", "expired");
    }
    return;
  }
  help.hidden = false;
  // Google Sign-In ต้องเริ่มจากเบราว์เซอร์ที่ Google รองรับ
  if (/FBAN|FBAV|FB_IAB|Messenger|Instagram|MSTeams|TeamsMobile|;\s*wv[);]/i.test(navigator.userAgent)) {
    button.hidden = true;
    showBrowserHelp("เปิด Meal Logger ใน Chrome หรือ Safari เพื่อเข้าสู่ระบบด้วย Google");
    return;
  }
  button.hidden = false;
  let activePopup = null;
  button.onclick = async () => {
    if (button.disabled) return;
    if (activePopup && !activePopup.closed) {
      activePopup.focus();
      return;
    }
    button.disabled = true;
    let signInWindow = null;
    try {
      const local = location.protocol === "http:" && ["localhost", "127.0.0.1"].includes(location.hostname);
      if (!local && location.protocol !== "https:") throw new Error("HTTPS required");
      const base64url = (bytes) => btoa(String.fromCharCode(...bytes))
        .replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
      const verifier = base64url(crypto.getRandomValues(new Uint8Array(48)));
      sessionStorage.setItem(key, JSON.stringify({verifier, time: Date.now()}));
      if (window.self !== window.top) {
        // Streamlit Cloud embeds the app in a sandbox that permits popups, not top-level navigation.
        signInWindow = window.open("about:blank", "_blank");
        if (!signInWindow) throw new Error("Popup blocked");
      }
      const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
      const next = new URL("/auth/v1/authorize", data.project);
      next.searchParams.set("provider", "google");
      next.searchParams.set("redirect_to", location.origin + "/");
      next.searchParams.set("code_challenge", base64url(new Uint8Array(digest)));
      next.searchParams.set("code_challenge_method", "s256");
      next.searchParams.set("prompt", "select_account");
      if (signInWindow) {
        signInWindow.location.replace(next.href);
        activePopup = signInWindow;
        button.disabled = false;
        announce("กรุณาเข้าสู่ระบบในแท็บใหม่ หากปิดแท็บไปแล้ว กดปุ่มเข้าสู่ระบบอีกครั้งได้");
      } else {
        location.assign(next.href);
      }
    } catch {
      if (signInWindow) signInWindow.close();
      try {
        sessionStorage.removeItem(key);
      } catch {
        // บางเบราว์เซอร์ปิดกั้นการอ่านและลบพื้นที่จัดเก็บ
      }
      button.disabled = false;
      showBrowserHelp("เริ่มเข้าสู่ระบบในหน้านี้ไม่ได้ คัดลอกลิงก์ไปเปิดใน Chrome หรือ Safari แล้วลองอีกครั้ง");
    }
  };
}
