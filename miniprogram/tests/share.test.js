const test = require("node:test");
const assert = require("node:assert/strict");
const {
  APP_SHARE_TITLE,
  buildCategoryShare,
  buildDetailShare,
  buildFeedShare,
  buildHomeShare,
  buildSearchShare,
  enableShareMenu
} = require("../utils/share");

test("share menu enables both friend and timeline entries", () => {
  const calls = [];
  const enabled = enableShareMenu({
    showShareMenu(options) {
      calls.push(options);
    }
  });

  assert.equal(enabled, true);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].withShareTicket, false);
  assert.deepEqual(calls[0].menus, ["shareAppMessage", "shareTimeline"]);
  assert.equal(enableShareMenu({}), false);
});

test("home share uses the current carousel image", () => {
  const share = buildHomeShare({
    image: "http://wx.example/featured.jpg",
    placeholder: "//wx.example/placeholder.jpg"
  });

  assert.deepEqual(share.appMessage, {
    title: APP_SHARE_TITLE,
    path: "/pages/index/index",
    imageUrl: "https://wx.example/featured.jpg"
  });
  assert.deepEqual(share.timeline, {
    title: APP_SHARE_TITLE,
    query: "",
    imageUrl: "https://wx.example/featured.jpg"
  });

  assert.deepEqual(buildHomeShare(null).appMessage, {
    title: APP_SHARE_TITLE,
    path: "/pages/index/index"
  });
});

test("detail share carries the post id, compact title and first media image", () => {
  const share = buildDetailShare(
    {
      id: "123456",
      text: "这是一段很长很长的微博正文，用来检查分享标题压缩和省略号是否正确显示",
      source: { text: "源微博正文" }
    },
    [
      {
        type: "video",
        poster: "http://wx.example/cover.jpg"
      },
      { type: "image", url: "https://wx.example/second.jpg" }
    ]
  );

  assert.equal(
    share.appMessage.title,
    "这是一段很长很长的微博正文，用来检查分享标题压缩…｜比格钱钱"
  );
  assert.equal(share.appMessage.path, "/pages/detail/detail?id=123456");
  assert.equal(share.appMessage.imageUrl, "https://wx.example/cover.jpg");
  assert.deepEqual(share.timeline, {
    title: share.appMessage.title,
    query: "id=123456",
    imageUrl: "https://wx.example/cover.jpg"
  });
});

test("detail share falls back to source text and default title", () => {
  const sourceShare = buildDetailShare(
    { id: "7", text: "", source: { text: "源微博正文" } },
    []
  );
  assert.equal(sourceShare.appMessage.title, "源微博正文｜比格钱钱");

  const emptyShare = buildDetailShare({ id: "8", text: "" }, []);
  assert.equal(emptyShare.appMessage.title, "微博详情｜比格钱钱");
});

test("category share preserves category id for message and timeline", () => {
  const share = buildCategoryShare("meme:chishi", "吃屎", [
    {
      media: [
        { type: "image", url: "https://wx.example/category.jpg" }
      ]
    }
  ]);

  assert.deepEqual(share.appMessage, {
    title: "吃屎｜比格钱钱",
    path: "/pages/category/category?category=meme%3Achishi",
    imageUrl: "https://wx.example/category.jpg"
  });
  assert.deepEqual(share.timeline, {
    title: "吃屎｜比格钱钱",
    query: "category=meme%3Achishi",
    imageUrl: "https://wx.example/category.jpg"
  });
});

test("search share preserves query, category and display scope", () => {
  const share = buildSearchShare(
    { query: "纸尿裤 偷吃", category: "meme:chishi", scopeName: "吃屎" },
    [
      {
        media: [
          { type: "image", url: "https://wx.example/result.jpg" }
        ]
      }
    ]
  );

  assert.equal(share.appMessage.title, "搜索「纸尿裤 偷吃」｜比格钱钱");
  assert.match(share.appMessage.path, /^\/pages\/search\/search\?/);
  assert.match(
    share.appMessage.path,
    /category=meme%3Achishi/
  );
  assert.match(share.appMessage.path, /scopeName=%E5%90%83%E5%B1%8E/);
  assert.equal(share.appMessage.imageUrl, "https://wx.example/result.jpg");
  assert.equal(
    share.timeline.query,
    share.appMessage.path.split("?")[1]
  );
});

test("feed share keeps list scope and grid mode", () => {
  const share = buildFeedShare(
    {
      feed: "home",
      meme: "meme:chishi",
      title: "N宗罪",
      grid: true
    },
    []
  );

  assert.equal(share.appMessage.title, "N宗罪｜比格钱钱");
  assert.equal(
    share.appMessage.path,
    "/pages/feed/feed?feed=home&meme=meme%3Achishi&title=N%E5%AE%97%E7%BD%AA&grid=1"
  );
  assert.equal(share.timeline.query, share.appMessage.path.split("?")[1]);
});
