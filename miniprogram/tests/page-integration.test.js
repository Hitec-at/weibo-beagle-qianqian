const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const miniprogramRoot = path.resolve(__dirname, "..");

function read(relativePath) {
  return fs.readFileSync(path.join(miniprogramRoot, relativePath), "utf8");
}

function pageConfig(relativePath) {
  return JSON.parse(read(relativePath));
}

function assertSharedCardPage(pageDirectory) {
  const config = pageConfig(pageDirectory + ".json");
  const wxml = read(pageDirectory + ".wxml");
  const wxss = read(pageDirectory + ".wxss");

  assert.equal(
    config.usingComponents["post-card"],
    "../../components/post-card/post-card"
  );
  assert.match(
    wxml,
    /<post-card[\s\S]*wx:for="\{\{posts\}\}"[\s\S]*wx:key="id"[\s\S]*post="\{\{item\}\}"[\s\S]*\/>/
  );
  assert.doesNotMatch(wxml, /class="result-card"/);
  assert.doesNotMatch(wxml, /class="result-media"/);
  assert.doesNotMatch(wxml, /class="post-badge"/);
  assert.doesNotMatch(wxml, /class="video-label"/);
  assert.doesNotMatch(wxss, /\.result-card\s*\{/);
  assert.doesNotMatch(wxss, /\.result-meta\s*\{/);
  assert.doesNotMatch(wxss, /\.badge-row\s*\{/);
  assert.doesNotMatch(wxss, /\.result-media\s*\{/);
}

test("search results use the shared post-card component", () => {
  assertSharedCardPage("pages/search/search");
});

test("category results use the shared post-card component", () => {
  assertSharedCardPage("pages/category/category");
});

test("shared post-card owns media taps and navigates to detail", () => {
  const cardWxml = read("components/post-card/post-card.wxml");
  assert.match(
    cardWxml,
    /<view wx:if="\{\{media\.length\}\}" class="post-card__media" catchtap="noop">/
  );
  assert.match(
    cardWxml,
    /<media-gallery[\s\S]*post-id="\{\{post\.id\}\}"[\s\S]*original-url="\{\{post\.original_url\}\}"/
  );
  assert.doesNotMatch(cardWxml, /wx:for="\{\{item\.pics\}\}"/);
});
