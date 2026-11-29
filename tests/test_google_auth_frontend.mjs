import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../assets/google-auth.js", import.meta.url));
const { default: mount } = await import("data:text/javascript;base64," + source.toString("base64"));
const project = "https://supabase.example.invalid";
const origin = "https://garden.example.invalid";

function setup({ua = "Chrome", embedded = false, openPopup = () => null, storageDenied = false,
                clipboardDenied = false, callback = false, storedProof = null} = {}) {
  const elements = new Map([
    ["[data-google-login]", {}], ["[role=status]", {dataset: {}}],
    ["[data-browser-help]", {}], ["[data-browser-url]", {
      focus() {}, select() { this.selected = true; },
    }],
    ["[data-copy-status]", {}], ["[data-copy-link]", {}],
  ]);
  let opened = 0;
  let destination;
  let copied;
  const triggers = [];
  const store = new Map();
  const guard = () => { if (storageDenied) throw new Error("Storage blocked"); };
  globalThis.sessionStorage = {
    getItem: key => { guard(); return store.get(key); },
    setItem: (key, value) => { guard(); store.set(key, value); },
    removeItem: key => { guard(); store.delete(key); },
  };
  if (storedProof) store.set("garden-table.pkce.supabase.example.invalid", JSON.stringify(storedProof));
  Object.defineProperty(globalThis, "navigator", {configurable: true, value: {
    userAgent: ua, clipboard: {writeText: value => {
      if (clipboardDenied) throw new Error("Clipboard blocked");
      copied = value;
    }},
  }});
  globalThis.location = {
    origin, protocol: "https:", pathname: "/~/+/", search: "?code=callback-placeholder",
    assign: value => { destination = value; },
  };
  globalThis.window = {
    self: {}, top: {}, open() { opened++; return openPopup(); },
  };
  if (!embedded) window.top = window.self;
  const element = key => elements.get(key);
  mount({parentElement: {querySelector: element}, data: {project, callback},
         setTriggerValue: (key, value) => triggers.push([key, value])});
  return {
    button: element("[data-google-login]"),
    help: element("[data-browser-help]"),
    status: element("[role=status]"),
    field: element("[data-browser-url]"),
    copy: element("[data-copy-link]"),
    triggers, store,
    opened: () => opened, destination: () => destination, copied: () => copied,
  };
}

test("Messenger and chat webviews show a clean link for an external browser", async () => {
  for (const ua of ["FBAN/MessengerForiOS;FBAV/1.0", "Android; wv) Chrome", "MSTeams"]) {
    const view = setup({ua, embedded: true, storageDenied: true});
    assert.equal(view.button.hidden, true);
    assert.equal(view.help.open, true);
    assert.equal(view.opened(), 0);
    await view.copy.onclick();
    assert.equal(view.copied(), origin + "/~/+/?signin=1");
  }
  const view = setup({ua: "FBAN/Messenger", clipboardDenied: true});
  await view.copy.onclick();
  assert.equal(view.field.selected, true);
});

test("a blocked popup or browser storage opens the recovery instructions", async () => {
  for (const storageDenied of [false, true]) {
    const view = setup({embedded: true, storageDenied});
    await view.button.onclick();
    assert.equal(view.help.open, true);
    assert.equal(view.button.disabled, false);
    assert.match(view.status.textContent, /Chrome หรือ Safari/);
    assert.equal(view.store.size, 0);
    assert.equal(view.destination(), undefined);
  }
});

test("a normal browser starts top-level Google OAuth without a popup", async () => {
  const view = setup();
  await view.button.onclick();
  const authorize = new URL(view.destination());
  assert.equal(authorize.origin, project);
  assert.equal(authorize.searchParams.get("redirect_to"), origin + "/");
  assert.equal(authorize.searchParams.get("provider"), "google");
  assert.equal(authorize.searchParams.get("code_challenge_method"), "s256");
  assert.match(authorize.searchParams.get("code_challenge"), /^[A-Za-z0-9_-]{43}$/);
  assert.equal(view.opened(), 0);
  assert.equal(view.store.size, 1);
});

test("cloud sign-in reuses an open Google tab and retries after the visitor closes it", async () => {
  const popups = [];
  const view = setup({embedded: true, openPopup() {
    const popup = {closed: false, focused: false, focus() { this.focused = true; },
      location: {replace(url) { this.href = url; }}};
    popups.push(popup);
    return popup;
  }});
  await Promise.all([view.button.onclick(), view.button.onclick()]);
  assert.equal(popups.length, 1);
  assert.equal(view.button.disabled, false);
  const proof = [...view.store.values()][0];
  await view.button.onclick();
  assert.equal(popups.length, 1);
  assert.equal(popups[0].focused, true);
  assert.equal([...view.store.values()][0], proof);

  popups[0].closed = true;
  await view.button.onclick();
  assert.equal(popups.length, 2);
  assert.notEqual([...view.store.values()][0], proof);
  const challenge = popup => new URL(popup.location.href).searchParams.get("code_challenge");
  assert.match(challenge(popups[1]), /^[A-Za-z0-9_-]{43}$/);
  assert.notEqual(challenge(popups[1]), challenge(popups[0]));
});

test("the callback still consumes the proof just once and hides the sign-in help", () => {
  const view = setup({callback: true, storedProof: {verifier: "v".repeat(64), time: Date.now()}});
  assert.equal(view.help.hidden, true);
  assert.deepEqual(view.triggers, [["proof", "v".repeat(64)]]);
  assert.equal(view.store.size, 0);
});
