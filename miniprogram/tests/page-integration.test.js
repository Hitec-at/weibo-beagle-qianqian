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

test("shared post-card does not repeat the fixed author or a detail call to action", () => {
  const cardWxml = read("components/post-card/post-card.wxml");

  assert.doesNotMatch(cardWxml, /post\.author/);
  assert.doesNotMatch(cardWxml, /查看详情/);
  assert.doesNotMatch(cardWxml, /bind:detail/);
});

test("media gallery opens images and videos through native WeChat previews", () => {
  const galleryWxml = read("components/media-gallery/media-gallery.wxml");
  const galleryJs = read("components/media-gallery/media-gallery.js");
  const galleryConfig = pageConfig("components/media-gallery/media-gallery.json");

  assert.match(galleryWxml, /bindtap="openMedia"/);
  assert.doesNotMatch(galleryWxml, /media-viewer|viewerVisible/);
  assert.match(galleryJs, /wx\.previewImage\(/);
  assert.match(galleryJs, /wx\.previewMedia\(/);
  assert.match(galleryJs, /showmenu:\s*true/);
  assert.equal(galleryConfig.usingComponents, undefined);
});

test("home and category templates omit internal counts, marks, and hierarchy labels", () => {
  const home = read("pages/index/index.wxml");
  const categories = read("pages/categories/categories.wxml");
  const category = read("pages/category/category.wxml");

  assert.doesNotMatch(home, /经典图 · 原微博|featured-count|四个入口|category-mark|category-count/);
  assert.doesNotMatch(categories, /四个入口|categories-intro|category-mark|category-count/);
  assert.doesNotMatch(category, /一级分类|二级条目|category-summary|child-mark|child-count/);
  assert.match(home, /class="home-footer"[\s\S]*\{\{timeRangeText\}\}[\s\S]*\{\{notice\}\}/);
  assert.match(read("pages/detail/detail.wxml"), /内容来自公开微博，版权归原作者所有。/);
});
