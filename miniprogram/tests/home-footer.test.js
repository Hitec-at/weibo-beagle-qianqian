const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const miniprogramRoot = path.resolve(__dirname, "..");

function loadHome(bootstrap) {
  const previousGetApp = global.getApp;
  const previousPage = global.Page;
  let definition;
  global.getApp = () => ({
    getClient() {
      return {
        async requestData(requestPath) {
          if (requestPath === "/bootstrap") return bootstrap;
          return { items: [] };
        }
      };
    }
  });
  global.Page = value => {
    definition = value;
  };

  const modulePath = require.resolve("../pages/index/index");
  delete require.cache[modulePath];
  require(modulePath);

  const page = Object.assign({}, definition);
  page.data = JSON.parse(JSON.stringify(definition.data || {}));
  page.setData = function setData(patch) {
    Object.assign(this.data, patch);
  };

  return {
    page,
    restore() {
      global.getApp = previousGetApp;
      global.Page = previousPage;
      delete require.cache[modulePath];
    }
  };
}

test("home footer contract keeps the collection range before the copyright notice", async () => {
  const loaded = loadHome({
    categories: [],
    time_range: {
      min_date: "2022-07-09",
      max_date: "2026-12-21",
      min_text: "2022-07-09 19:29",
      max_text: "2026-12-21 09:08"
    },
    notice:
      "内容来自公开微博，版权归@比格钱钱 所有；页面引用的评论、截图、图片、视频及转发素材，版权归相应原作者所有。如涉侵权，请通过原微博联系删除。"
  });
  try {
    await loaded.page.onLoad();
    assert.equal(
      loaded.page.data.timeRangeText,
      "内容收录：2022年7月9日 至 2026年12月21日"
    );
    assert.equal(
      loaded.page.data.notice,
      "内容来自公开微博，版权归@比格钱钱 所有；页面引用的评论、截图、图片、视频及转发素材，版权归相应原作者所有。如涉侵权，请通过原微博联系删除。"
    );
  } finally {
    loaded.restore();
  }

  const home = fs.readFileSync(
    path.join(miniprogramRoot, "pages/index/index.wxml"),
    "utf8"
  );
  assert.match(
    home,
    /<view class="home-footer">\s*<view class="home-range">\{\{timeRangeText\}\}<\/view>\s*<view wx:if="\{\{notice\}\}" class="home-notice">\{\{notice\}\}<\/view>\s*<\/view>/
  );
});

test("home footer contract keeps an explicit empty-state label when no range exists", async () => {
  const loaded = loadHome({
    categories: [],
    time_range: { min_date: "", max_date: "" },
    notice:
      "内容来自公开微博，版权归@比格钱钱 所有；页面引用的评论、截图、图片、视频及转发素材，版权归相应原作者所有。如涉侵权，请通过原微博联系删除。"
  });
  try {
    await loaded.page.onLoad();
    assert.equal(loaded.page.data.timeRangeText, "暂无收录内容");
  } finally {
    loaded.restore();
  }
});
