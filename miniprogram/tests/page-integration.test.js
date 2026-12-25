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
  assert.match(cardWxml, /max-width-rpx="\{\{650\}\}"/);
  assert.doesNotMatch(cardWxml, /inline-swipe/);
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
  assert.match(galleryWxml, /class="media-swiper"/);
  assert.match(galleryWxml, /bindchange="onSwiperChange"/);
  assert.match(galleryWxml, /bindload="onImageLoad"/);
  assert.doesNotMatch(galleryWxml, /media-viewer|viewerVisible/);
  assert.match(galleryJs, /wx\.previewImage\(/);
  assert.match(galleryJs, /wx\.previewMedia\(/);
  assert.match(galleryJs, /showmenu:\s*true/);
  assert.equal(galleryConfig.usingComponents, undefined);
});

test("home and category templates omit internal counts, marks, and hierarchy labels", () => {
  const home = read("pages/index/index.wxml");
  const category = read("pages/category/category.wxml");

  assert.doesNotMatch(home, /经典图 · 原微博|featured-count|四个入口|category-mark|category-count/);
  assert.doesNotMatch(category, /一级分类|二级条目|category-summary|child-mark|child-count/);
  assert.match(
    home,
    /class="home-footer">[\s\S]*class="home-range">\{\{timeRangeText\}\}[\s\S]*class="home-notice">\{\{notice\}\}/
  );
  assert.match(
    read("pages/detail/detail.wxml"),
    /内容来自公开微博，版权归@比格钱钱 所有；页面引用的评论、截图、图片、视频及转发素材，版权归相应原作者所有。如涉侵权，请通过原微博联系删除。/
  );
});

test("all primary and secondary category cards stay white without positional tints", () => {
  const homeStyles = read("pages/index/index.wxss");
  const categoryStyles = read("pages/category/category.wxss");

  assert.match(
    homeStyles,
    /\.category-card\s*\{[\s\S]*background:\s*#ffffff;/
  );
  assert.doesNotMatch(homeStyles, /\.category-card:nth-child/);
  assert.match(
    categoryStyles,
    /\.child-card\s*\{[\s\S]*background:\s*#ffffff;/
  );
  assert.doesNotMatch(categoryStyles, /\.child-card:nth-child/);
});

test("home uses a portrait peeking carousel without a photo backdrop", () => {
  const home = read("pages/index/index.wxml");
  const styles = read("pages/index/index.wxss");

  assert.match(home, /previous-margin="112rpx"/);
  assert.match(home, /next-margin="112rpx"/);
  assert.match(home, /bindchange="onCarouselChange"/);
  assert.match(home, /class="featured-dot/);
  assert.doesNotMatch(styles, /home-backdrop|featured-shell[\s\S]*url\(/);
  assert.match(styles, /width:\s*492rpx/);
  assert.match(styles, /height:\s*656rpx/);
});

test("home carousel dots sit outside the swiper with fixed slots", () => {
  const home = read("pages/index/index.wxml");
  const styles = read("pages/index/index.wxss");
  const dots = home.indexOf('class="featured-dots"');

  assert.ok(dots > home.lastIndexOf("</swiper>"));
  assert.match(home, /class="featured-dot-slot"[\s\S]*class="featured-dot /);
  assert.match(styles, /\.featured-shell\s*\{[\s\S]*position:\s*relative/);
  assert.match(styles, /\.featured-dots\s*\{[\s\S]*position:\s*absolute/);
  assert.match(styles, /\.featured-dots\s*\{[\s\S]*pointer-events:\s*none/);
  assert.match(styles, /\.featured-dot-slot\s*\{[\s\S]*width:\s*28rpx/);
});

test("home carousel renders featured video covers and plays only after tap", () => {
  const home = read("pages/index/index.wxml");
  const script = read("pages/index/index.js");
  const styles = read("pages/index/index.wxss");

  assert.match(home, /class="featured-play-button"[\s\S]*catchtap="playFeaturedVideo"/);
  assert.match(
    home,
    /src="\{\{item\.image\}\}"[\s\S]*data-id="\{\{item\.id\}\}"[\s\S]*bindtap="openDetail"/
  );
  assert.doesNotMatch(home, /class="featured-play-hit"/);
  assert.match(home, /<video[\s\S]*wx:if="\{\{item\.videoUrl\}\}"[\s\S]*autoplay/);
  assert.match(home, /class="featured-video-close"[\s\S]*catchtap="stopFeaturedVideo"/);
  assert.match(home, /精选微博整理中/);
  assert.doesNotMatch(home, /精选图整理中/);
  assert.match(script, /requestData\("\/featured"\)/);
  assert.match(script, /requestData\(\s*"\/posts\/" \+ encodeURIComponent\(item\.id\) \+ "\/video"/);
  assert.match(script, /onCarouselChange[\s\S]*_stopFeaturedVideos/);
  assert.match(script, /onHide\(\)[\s\S]*_stopFeaturedVideos/);
  assert.match(styles, /\.featured-video\s*\{[\s\S]*position:\s*absolute/);
  assert.match(styles, /\.featured-play-button\s*\{[\s\S]*width:\s*180rpx/);
});

test("detail enables inline image swiping while feeds keep compact grids", () => {
  const detail = read("pages/detail/detail.wxml");
  const gallery = read("components/media-gallery/media-gallery.wxml");
  const styles = read("components/media-gallery/media-gallery.wxss");

  assert.match(detail, /inline-swipe="\{\{true\}\}"/);
  assert.match(gallery, /bindtap="tapInlineMedia"/);
  assert.match(styles, /width:\s*604rpx/);
  assert.match(styles, /height:\s*806rpx/);
});

test("all pages expose native friend and timeline sharing", () => {
  const pages = [
    "pages/index/index",
    "pages/category/category",
    "pages/search/search",
    "pages/feed/feed",
    "pages/detail/detail"
  ];

  pages.forEach(page => {
    const script = read(page + ".js");
    assert.match(script, /onShareAppMessage\s*\(/);
    assert.match(script, /onShareTimeline\s*\(/);
    assert.match(script, /enableShareMenu\(\)/);
  });

  const detail = read("pages/detail/detail.wxml");
  const detailStyles = read("pages/detail/detail.wxss");
  assert.match(
    detail,
    /<button class="share-button" open-type="share">分享给朋友<\/button>/
  );
  assert.match(detailStyles, /\.share-button::after\s*\{[\s\S]*border:\s*0;/);
});

test("detail media counter and dots stay fixed outside the swiper", () => {
  const gallery = read("components/media-gallery/media-gallery.wxml");
  const styles = read("components/media-gallery/media-gallery.wxss");
  const indicators = gallery.indexOf('class="media-swiper__indicators"');

  assert.ok(indicators > gallery.lastIndexOf("</swiper>"));
  assert.match(
    gallery,
    /class="media-swiper__counter">\{\{currentLabel\}\}/
  );
  assert.match(
    gallery,
    /class="media-swiper__dot-slot"[\s\S]*class="media-swiper__dot /
  );
  assert.match(
    gallery,
    /wx:if="\{\{swiperDots\.length <= 5\}\}"[\s\S]*class="media-swiper__dots"/
  );
  assert.match(
    styles,
    /\.media-swiper__indicators\s*\{[\s\S]*position:\s*absolute/
  );
  assert.match(
    styles,
    /\.media-swiper__indicators\s*\{[\s\S]*pointer-events:\s*none/
  );
  assert.match(
    styles,
    /\.media-swiper__counter\s*\{[\s\S]*width:\s*128rpx/
  );
  assert.match(
    styles,
    /\.media-swiper__dot-slot\s*\{[\s\S]*width:\s*32rpx/
  );
});

test("orphan category overview page is removed", () => {
  const app = pageConfig("app.json");
  assert.doesNotMatch(read("app.json"), /pages\/categories\/categories/);
  assert.equal(app.pages.includes("pages/categories/categories"), false);
  for (const suffix of [".js", ".json", ".wxml", ".wxss"]) {
    assert.equal(
      fs.existsSync(path.join(miniprogramRoot, "pages/categories/categories" + suffix)),
      false
    );
  }
});

test("mini program uses the approved pale-green white-card palette", () => {
  const styles = [
    read("app.wxss"),
    read("pages/index/index.wxss"),
    read("pages/category/category.wxss"),
    read("pages/search/search.wxss"),
    read("components/post-card/post-card.wxss"),
    read("components/media-gallery/media-gallery.wxss")
  ].join("\n");
  const app = pageConfig("app.json");

  assert.equal(app.window.navigationBarBackgroundColor, "#e7f1df");
  assert.equal(app.window.backgroundColor, "#e7f1df");
  assert.match(styles, /#e7f1df/);
  assert.match(styles, /#2f672a/);
  assert.match(styles, /#7fa46f/);
  assert.doesNotMatch(
    styles,
    /#eef5e6|#6f9f5f|#31513e|#ecf6e3|#f2f7e6|#e8f3e0|#edf6e6/
  );
});
