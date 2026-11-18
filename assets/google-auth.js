// The proof for this sign-in stays in this browser tab across the Google redirect.
export default function ({parentElement, data, setTriggerValue}) {
  const button = parentElement.querySelector("button");
  const status = parentElement.querySelector("[role=status]");
  const key = "garden-table.pkce." + new URL(data.project).hostname;
  const announce = (message) => { status.textContent = message; };
  if (data.callback) {
    button.hidden = true;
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
  button.hidden = false;
  button.onclick = async () => {
    button.disabled = true;
    try {
      const local = location.protocol === "http:" && ["localhost", "127.0.0.1"].includes(location.hostname);
      if (!local && location.protocol !== "https:") throw new Error("HTTPS required");
      const base64url = (bytes) => btoa(String.fromCharCode(...bytes))
        .replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
      const verifier = base64url(crypto.getRandomValues(new Uint8Array(48)));
      const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
      const next = new URL("/auth/v1/authorize", data.project);
      next.searchParams.set("provider", "google");
      next.searchParams.set("redirect_to", location.origin + "/");
      next.searchParams.set("code_challenge", base64url(new Uint8Array(digest)));
      next.searchParams.set("code_challenge_method", "s256");
      next.searchParams.set("prompt", "select_account");
      sessionStorage.setItem(key, JSON.stringify({verifier, time: Date.now()}));
      location.assign(next.href);
    } catch {
      button.disabled = false;
      announce("เริ่มเข้าสู่ระบบไม่ได้ กรุณาเปิดเว็บโดยตรงและอนุญาตพื้นที่จัดเก็บของแท็บนี้");
    }
  };
}
