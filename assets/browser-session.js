export default function ({parentElement, data, setStateValue}) {
  const anchor = parentElement.querySelector("span");
  const key = "garden-table.browser-session.v1." + new URL(data.project).hostname;
  const command = data.command;

  // เก็บรหัสสุ่มของเบราว์เซอร์ คีย์ API และโทเคน Supabase อยู่ฝั่งเซิร์ฟเวอร์
  if (command && anchor.gardenCommand !== command.id) {
    anchor.gardenCommand = command.id;
    anchor.gardenCommandOK = false;
    try {
      if (command.op === "save") localStorage.setItem(key, command.marker);
      if (command.op === "clear" && localStorage.getItem(key) === command.marker) {
        localStorage.removeItem(key);
      }
      anchor.gardenCommandOK = true;
    } catch {
      // เบราว์เซอร์ที่ปิดกั้นพื้นที่จัดเก็บยังใช้งานในแท็บปัจจุบันได้
    }
  }

  function publish() {
    let marker = "";
    try {
      marker = localStorage.getItem(key) || "";
    } catch {
      // บอกเซิร์ฟเวอร์ว่าไม่พบการเข้าสู่ระบบที่จำไว้
    }
    const state = {marker, receipt: anchor.gardenCommand || "", ok: anchor.gardenCommandOK === true};
    const signature = JSON.stringify(state);
    if (anchor.gardenState !== signature) {
      anchor.gardenState = signature;
      setStateValue("sync", state);
    }
  }

  publish();
  const changed = (event) => {
    if (event.key === key || event.key === null) publish();
  };
  window.addEventListener("storage", changed);
  return () => window.removeEventListener("storage", changed);
}
