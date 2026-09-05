"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {spawn} = require("node:child_process");

const delay = ms => new Promise(resolve => setTimeout(resolve, ms));

class ChromiumSession {
  constructor(browserPath, profilePrefix = ".dashboard-cdp-") {
    this.browserPath = browserPath;
    this.profile = fs.mkdtempSync(path.join(process.cwd(), profilePrefix));
    this.pending = new Map();
    this.nextId = 0;
    this.errors = [];
    this.network = [];
  }

  async launch(url, {windowSize = "1440,1050", timezone, preload = ""} = {}) {
    this.browser = spawn(this.browserPath, [
      "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
      "--remote-debugging-port=0", "--remote-debugging-address=127.0.0.1",
      `--window-size=${windowSize}`, `--user-data-dir=${this.profile}`, "about:blank",
    ], {stdio: ["ignore", "ignore", "pipe"]});
    const endpoint = await new Promise((resolve, reject) => {
      let output = "";
      const timeout = setTimeout(() => reject(new Error("Browser did not expose CDP")), 20000);
      this.browser.once("error", error => { clearTimeout(timeout); reject(error); });
      this.browser.stderr.on("data", data => {
        output += data.toString();
        const match = output.match(/DevTools listening on (ws:\/\/[^\s]+)/);
        if (match) { clearTimeout(timeout); resolve(match[1]); }
      });
    });
    this.socket = new WebSocket(endpoint);
    await new Promise((resolve, reject) => {
      this.socket.addEventListener("open", resolve);
      this.socket.addEventListener("error", reject);
    });
    this.socket.addEventListener("message", event => {
      const message = JSON.parse(event.data);
      if (message.method === "Runtime.exceptionThrown") this.errors.push(message.params.exceptionDetails);
      if (message.method === "Network.requestWillBeSent") this.network.push(message.params.request.url);
      const callback = this.pending.get(message.id);
      if (!callback) return;
      this.pending.delete(message.id);
      clearTimeout(callback.timeout);
      if (message.error) callback.reject(new Error(JSON.stringify(message.error)));
      else callback.resolve(message.result);
    });
    const target = await this.send("Target.createTarget", {url: "about:blank"}, null);
    this.session = (await this.send("Target.attachToTarget",
      {targetId: target.targetId, flatten: true}, null)).sessionId;
    await this.send("Runtime.enable");
    await this.send("Page.enable");
    await this.send("Network.enable");
    if (timezone) await this.send("Emulation.setTimezoneOverride", {timezoneId: timezone});
    if (preload) await this.send("Page.addScriptToEvaluateOnNewDocument", {source: preload});
    await this.send("Page.navigate", {url});
  }

  send(method, params = {}, sessionId = this.session) {
    return new Promise((resolve, reject) => {
      const id = ++this.nextId;
      const timeout = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error(`CDP timeout: ${method}`));
      }, 15000);
      this.pending.set(id, {resolve, reject, timeout});
      const message = {id, method, params};
      if (sessionId) message.sessionId = sessionId;
      this.socket.send(JSON.stringify(message));
    });
  }

  async evaluate(expression) {
    const result = await this.send("Runtime.evaluate",
      {expression, awaitPromise: true, returnByValue: true});
    assert.equal(result.exceptionDetails, undefined, JSON.stringify(result.exceptionDetails));
    return result.result.value;
  }

  async until(expression, label = expression, attempts = 120) {
    for (let attempt = 0; attempt < attempts; attempt += 1) {
      if (await this.evaluate(expression)) return;
      await delay(40);
    }
    throw new Error(`Timed out: ${label}`);
  }

  async close() {
    for (const callback of this.pending.values()) clearTimeout(callback.timeout);
    this.pending.clear();
    this.socket?.close();
    if (this.browser && this.browser.exitCode === null) {
      const exited = new Promise(resolve => this.browser.once("exit", resolve));
      this.browser.kill();
      await exited;
    }
    fs.rmSync(this.profile, {recursive: true, force: true, maxRetries: 10, retryDelay: 100});
  }
}

module.exports = {ChromiumSession, delay};
