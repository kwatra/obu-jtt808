"use strict";

const fs = require("node:fs");
const path = require("node:path");
const {execFileSync} = require("node:child_process");

function withoutFences(text) {
  let fence = null;
  return text.split(/\r?\n/).map(line => {
    const mark = line.match(/^ {0,3}(`{3,}|~{3,})(.*)$/);
    if (fence) {
      if (mark && mark[1][0] === fence[0] && mark[1].length >= fence.length && !mark[2].trim()) fence = null;
      return "";
    }
    if (mark) { fence = mark[1]; return ""; }
    return line;
  }).join("\n");
}

function anchors(text) {
  const ids = new Set();
  for (const match of withoutFences(text).matchAll(/^ {0,3}#{1,6}\s+(.+?)(?:\s+#+)?\s*$/gm)) {
    const base = match[1].toLowerCase().replace(/<[^>]+>/g, "")
      .replace(/[^\p{L}\p{M}\p{N}\s_-]/gu, "").replace(/\s/g, "-");
    let id = base, suffix = 0;
    while (ids.has(id)) id = `${base}-${++suffix}`;
    ids.add(id);
  }
  for (const match of withoutFences(text).matchAll(/<[a-z][^>]*\bid=["']([^"']+)["']/gi)) ids.add(match[1]);
  return ids;
}

function check(root) {
  const names = execFileSync("git", ["-C", root, "ls-files", "-z", "--cached", "--others",
    "--exclude-standard", "--", "*.md"], {encoding: "utf8"}).split("\0").filter(Boolean);
  const files = [...new Set(names)].filter(name => fs.existsSync(path.resolve(root, name)));
  const contents = new Map(files.map(name => {
    const file = path.resolve(root, name);
    return [file, fs.readFileSync(file, "utf8")];
  }));
  const headings = new Map([...contents].map(([file, text]) => [file, anchors(text)]));
  const errors = [];
  let checked = 0;
  for (const [file, text] of contents) {
    const prose = withoutFences(text).replace(/(`+)[^\n]*?\1/g, "");
    // Inline Markdown links/images; external URLs are deliberately not fetched.
    for (const match of prose.matchAll(/!?\[[^\]]*\]\((?:<([^>]+)>|([^\s)]+))(?:\s+"[^"]*")?\)/g)) {
      const link = match[1] || match[2];
      if (/^(?:[a-z][a-z0-9+.-]*:|\/\/)/i.test(link)) continue;
      checked++;
      let reason;
      try {
        const index = link.indexOf("#");
        const relative = index < 0 ? link : link.slice(0, index);
        const hash = index < 0 ? "" : decodeURIComponent(link.slice(index + 1));
        const target = relative ? path.resolve(path.dirname(file), decodeURIComponent(relative.split("?")[0])) : file;
        const inside = path.relative(root, target);
        if (inside === ".." || inside.startsWith(`..${path.sep}`) || path.isAbsolute(inside)) {
          reason = "target outside repository";
        } else if (!fs.existsSync(target)) {
          reason = "missing local target";
        } else if (hash && headings.has(target) && !headings.get(target).has(hash)) {
          reason = "missing heading/anchor";
        }
      } catch (error) {
        if (!(error instanceof URIError)) throw error;
        reason = "invalid percent-encoded link";
      }
      if (reason) errors.push({file: path.relative(root, file), link, reason});
    }
  }
  return {markdown_files: files.length, local_links_checked: checked, errors};
}

function main(args) {
  if (args.length === 1 && ["--help", "-h"].includes(args[0])) {
    console.log("Usage: node tools\\check_doc_links.js [--root <repository>]\n" +
      "Check inline local Markdown file/heading links, including untracked non-ignored docs.\n" +
      "Defaults to this script's repository, independently of the working directory.\n" +
      "Does not fetch external URLs or validate reference-style/HTML links.");
    return;
  }
  if (args.length && (args.length !== 2 || args[0] !== "--root")) {
    throw new Error("Expected --root <repository> or --help");
  }
  const root = path.resolve(args[1] || path.join(__dirname, ".."));
  const result = check(root);
  console.log(JSON.stringify(result, null, 2));
  process.exitCode = result.errors.length ? 1 : 0;
}

if (require.main === module) {
  try { main(process.argv.slice(2)); }
  catch (error) { console.error(`Documentation link check failed: ${error.message}`); process.exitCode = 2; }
}

module.exports = {anchors, check, withoutFences};
