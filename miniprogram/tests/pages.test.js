const test = require("node:test");
const assert = require("node:assert/strict");

const categories = [
  {
    id: "memes",
    name: "N宗罪",
    description: "钱钱犯下的坏事，包括但不限于吃屎、翻垃圾。",
    visible: true,
    order: 10,
    count: 8,
    children: [
      {
        id: "meme:chishi",
        name: "吃屎",
        description: "偷吃屎，连有屎的纸尿裤和鸡屎都不放过。",
        visible: true,
        order: 1,
        count: 3
      }
    ]
  },
  {
    id: "fan-memes",
    name: "i钱创作",
    description: "大家给钱钱起的爱称、外号，还有围绕这些称呼整的活。",
    visible: true,
    order: 20,
    count: 2,
    children: [
      {
        id: "meme:pangzhuazhua",
        name: "胖爪爪",
        description: "钱钱胖乎乎的爪子，被粉丝写成各种离谱小剧场。",
        visible: true,
        order: 5,
        count: 1
      },
      {
        id: "meme:cunzhang",
        name: "钱田村故事",
        description: "钱田村系列整活：垃圾分类、上贡、审案都归钱村长管。",
        visible: true,
        order: 6,
        count: 1
      },
      {
        id: "alias:cunzhang",
        kind: "alias",
        alias_key: "cunzhang",
        name: "村长",
        description: "大家叫钱钱“村长”，钱田村梗的头号称呼。",
        visible: true,
        order: 7,
        count: 1
      },
      {
        id: "alias:yang-qianqian",
        kind: "alias",
        alias_key: "yang-qianqian",
        name: "杨钱钱",
        description: "小杨和钱钱的合体称呼，自带家属感。",
        visible: true,
        order: 8,
        count: 0
      },
      {
        id: "alias:lao-zhu",
        kind: "alias",
        alias_key: "lao-zhu",
        name: "老猪",
        description: "听着像嫌弃，其实是粉丝对钱钱的亲昵称呼。",
        visible: true,
        order: 9,
        count: 1
      },
      {
        id: "alias:hua-zhu",
        kind: "alias",
        alias_key: "hua-zhu",
        name: "花猪",
        description: "形容钱钱三色毛和乡土气质的爱称。",
        visible: true,
        order: 10,
        count: 0
      },
      {
        id: "alias:gonggong",
        kind: "alias",
        alias_key: "gonggong",
        name: "公公",
        description: "粉丝在互动评论里给钱钱起的戏称。",
        visible: true,
        order: 11,
        count: 0
      }
    ]
  },
  {
    id: "meme:chongni",
    name: "比格之家",
    description: "小杨一家的比格式互动",
    visible: true,
    order: 30,
    count: 1,
    children: []
  },
  {
    id: "mengqian-interactions",
    name: "萌钱互动",
    description: "钱钱和比格犬受害者联盟的互动、关系线和 CP 讨论。",
    visible: true,
    order: 40,
    count: 1,
    children: []
  }
];

function loadPage(relativePath, options) {
  const previousGetApp = global.getApp;
  const previousPage = global.Page;
  const previousWx = global.wx;
  let definition;
  global.getApp = () => options.app;
  global.Page = value => {
    definition = value;
  };
  global.wx = Object.assign(
    {
      setNavigationBarTitle() {},
      navigateTo() {},
      pageScrollTo() {},
      stopPullDownRefresh() {}
    },
    options.wx || {}
  );

  const modulePath = require.resolve(relativePath);
  delete require.cache[modulePath];
  require(modulePath);

  const page = Object.assign({}, definition);
  page.data = JSON.parse(JSON.stringify(definition.data || {}));
  page.setData = function setData(patch, callback) {
    Object.assign(this.data, patch);
    if (callback) callback.call(this);
  };

  return {
    page,
    restore() {
      global.getApp = previousGetApp;
      global.Page = previousPage;
      global.wx = previousWx;
      delete require.cache[modulePath];
    }
  };
}

test("homepage loads the four categories and featured items from the dedicated endpoint", async () => {
  const requests = [];
  const app = {
    getClient() {
      return {
        async requestData(path, data) {
          requests.push({ path, data });
          if (path === "/bootstrap") {
            return {
              categories,
              time_range: {
                min_text: "2024-01-01 10:00",
                max_text: "2026-12-15 10:00",
                min_date: "2024-01-01",
                max_date: "2026-12-15"
              },
              notice:
                "内容来自公开微博，版权归@比格钱钱 所有；页面引用的评论、截图、图片、视频及转发素材，版权归相应原作者所有。如涉侵权，请通过原微博联系删除。"
            };
          }
          if (path === "/featured") {
            return {
              source: "manual",
              items: [
                {
                  id: "video",
                  text: "精选视频",
                  featured_media: {
                    type: "video",
                    source: 0,
                    video_index: 0,
                    poster: "v.jpg"
                  }
                },
                {
                  id: "image",
                  text: "精选图片",
                  counts: { likes: 8 },
                  featured_media: {
                    type: "image",
                    thumb: "i-thumb.jpg",
                    url: "i.jpg"
                  }
                }
              ]
            };
          }
          throw new Error("unexpected request: " + path);
        }
      };
    }
  };
  const loaded = loadPage("../pages/index/index", { app });
  try {
    await loaded.page.onLoad();
    assert.deepEqual(loaded.page.data.categories.map(item => item.name), [
      "N宗罪",
      "i钱创作",
      "比格之家",
      "萌钱互动"
    ]);
    assert.deepEqual(
      loaded.page.data.carousel.map(item => item.id),
      ["video", "image"]
    );
    assert.deepEqual(
      loaded.page.data.carousel.map(item => item.type),
      ["video", "image"]
    );
    assert.equal(loaded.page.data.posts, undefined);
    assert.equal(
      loaded.page.data.notice,
      "内容来自公开微博，版权归@比格钱钱 所有；页面引用的评论、截图、图片、视频及转发素材，版权归相应原作者所有。如涉侵权，请通过原微博联系删除。"
    );
    assert.equal(
      loaded.page.data.timeRangeText,
      "内容收录：2024年1月1日 至 2026年12月15日"
    );
    assert.equal(loaded.page.data.carouselIndex, 0);
    loaded.page.onCarouselChange({ detail: { current: 3 } });
    assert.equal(loaded.page.data.carouselIndex, 1);
    assert.equal(loaded.page.data.currentCarousel, undefined);
    assert.equal(requests[1].path, "/featured");
  } finally {
    loaded.restore();
  }
});

test("homepage resolves a featured video only after tap and pauses it on swipe", async () => {
  const requests = [];
  const app = {
    getClient() {
      return {
        async requestData(path, data) {
          requests.push({ path, data });
          if (path === "/bootstrap") {
            return {
              categories,
              time_range: { min_date: "", max_date: "" },
              notice: "声明"
            };
          }
          if (path === "/featured") {
            return {
              source: "manual",
              items: [
                {
                  id: "video-1",
                  text: "会说话的猪猪",
                  featured_media: {
                    type: "video",
                    source: 0,
                    video_index: 1,
                    poster: "poster.jpg"
                  }
                }
              ]
            };
          }
          if (path === "/posts/video-1/video") {
            return { url: "https://video.example/play.mp4", poster: "poster.jpg" };
          }
          throw new Error("unexpected request: " + path);
        }
      };
    }
  };
  const loaded = loadPage("../pages/index/index", {
    app,
    wx: { showToast() {} }
  });
  try {
    await loaded.page.onLoad();
    assert.equal(loaded.page.data.carousel[0].videoUrl, "");
    await loaded.page.playFeaturedVideo({
      currentTarget: { dataset: { index: 0 } }
    });
    assert.equal(loaded.page.data.videoPlayingIndex, 0);
    assert.equal(
      loaded.page.data.carousel[0].videoUrl,
      "https://video.example/play.mp4"
    );
    assert.deepEqual(requests[2], {
      path: "/posts/video-1/video",
      data: { source: 0, video_index: 1 }
    });

    loaded.page.onCarouselChange({ detail: { current: 0 } });
    assert.equal(loaded.page.data.videoPlayingIndex, -1);
    assert.equal(loaded.page.data.carousel[0].videoUrl, "");
  } finally {
    loaded.restore();
  }
});

test("homepage ignores a featured video response after leaving the page", async () => {
  let resolveVideo;
  const app = {
    getClient() {
      return {
        async requestData(path) {
          if (path === "/bootstrap") {
            return {
              categories,
              time_range: { min_date: "", max_date: "" },
              notice: "声明"
            };
          }
          if (path === "/featured") {
            return {
              source: "manual",
              items: [
                {
                  id: "video-late",
                  text: "会说话的猪猪",
                  featured_media: {
                    type: "video",
                    source: 0,
                    video_index: 0,
                    poster: "poster.jpg"
                  }
                }
              ]
            };
          }
          if (path === "/posts/video-late/video") {
            return new Promise(resolve => {
              resolveVideo = resolve;
            });
          }
          throw new Error("unexpected request: " + path);
        }
      };
    }
  };
  const loaded = loadPage("../pages/index/index", { app });
  try {
    await loaded.page.onLoad();
    const pending = loaded.page.playFeaturedVideo({
      currentTarget: { dataset: { index: 0 } }
    });
    loaded.page.onHide();
    resolveVideo({ url: "https://video.example/late.mp4" });
    await pending;

    assert.equal(loaded.page.data.videoPlayingIndex, -1);
    assert.equal(loaded.page.data.carousel[0].videoUrl, "");
    assert.equal(loaded.page.data.carousel[0].videoLoading, false);
  } finally {
    loaded.restore();
  }
});

test("homepage search focuses the input, rejects blank input and navigates on enter", () => {
  const urls = [];
  const loaded = loadPage("../pages/index/index", {
    app: { getClient() { throw new Error("not used"); } },
    wx: {
      navigateTo(options) {
        urls.push(options.url);
      }
    }
  });
  try {
    loaded.page.openSearch();
    assert.equal(loaded.page.data.searching, true);
    assert.equal(loaded.page.data.searchFocus, true);

    loaded.page.onSearchInput({ detail: { value: "   " } });
    loaded.page.submitSearch();
    assert.equal(loaded.page.data.searchError, "请输入搜索词");
    assert.equal(urls.length, 0);

    loaded.page.onSearchInput({ detail: { value: " 纸尿裤 偷吃 " } });
    loaded.page.submitSearch();
    assert.match(urls[0], /^\/pages\/search\/search\?q=/);
    assert.match(urls[0], /%E7%BA%B8%E5%B0%BF%E8%A3%A4%20%E5%81%B7%E5%90%83/);
  } finally {
    loaded.restore();
  }
});

test("search page passes the decoded query and category scope to the backend", async () => {
  const requests = [];
  const app = {
    getClient() {
      return {
        async requestData(path, data) {
          requests.push({ path, data });
          return {
            items: [],
            total: 0,
            page: 1,
            has_more: false,
            sorts: [
              { value: "relevance", label: "相关度" },
              { value: "hot", label: "热门" },
              { value: "latest", label: "最新" },
              { value: "earliest", label: "最早" }
            ]
          };
        }
      };
    }
  };
  const loaded = loadPage("../pages/search/search", { app });
  try {
    await loaded.page.onLoad({
      q: "%E7%BA%B8%E5%B0%BF%E8%A3%A4",
      category: "meme%3Achishi",
      scopeName: "%E5%90%83%E5%B1%8E"
    });
    assert.equal(loaded.page.data.query, "纸尿裤");
    assert.equal(loaded.page.data.scope, "meme:chishi");
    assert.equal(loaded.page.data.scopeName, "吃屎");
    assert.equal(loaded.page.data.sort, "relevance");
    assert.equal(loaded.page.data.searched, true);
    assert.deepEqual(requests[0], {
      path: "/search",
      data: {
        q: "纸尿裤",
        page: 1,
        page_size: 20,
        sort: "relevance",
        category: "meme:chishi"
      }
    });

    await loaded.page.changeSort({
      currentTarget: { dataset: { sort: "latest" } }
    });
    assert.equal(requests[requests.length - 1].data.sort, "latest");
    assert.equal(requests[requests.length - 1].data.page, 1);
  } finally {
    loaded.restore();
  }
});

test("category group stays on children until a scoped search is submitted", async () => {
  const requests = [];
  const app = {
    getClient() {
      return {
        async requestData(path, data) {
          requests.push({ path, data });
          if (path === "/categories") return { categories };
          return { items: [{ id: "p1", time_text: "今天", author: "比格钱钱", text: "纸尿裤", counts: {} }], total: 1, page: 1, has_more: false };
        }
      };
    }
  };
  const loaded = loadPage("../pages/category/category", { app });
  try {
    await loaded.page.onLoad({ category: "memes" });
    assert.equal(loaded.page.data.isGroup, true);
    assert.deepEqual(loaded.page.data.children.map(item => item.name), ["吃屎"]);
    assert.equal(requests.filter(item => item.path === "/posts").length, 0);

    loaded.page.onInput({ detail: { value: "纸尿裤" } });
    await loaded.page.submitSearch();
    const searchRequest = requests[requests.length - 1];
    assert.equal(searchRequest.path, "/search");
    assert.equal(searchRequest.data.category, "memes");
    assert.equal(searchRequest.data.sort, "relevance");
    assert.equal(loaded.page.data.posts.length, 1);

    loaded.page.clearSearch();
    assert.equal(loaded.page.data.activeQuery, "");
    assert.equal(loaded.page.data.posts.length, 0);
    assert.equal(loaded.page.data.summaryText, undefined);
  } finally {
    loaded.restore();
  }
});

test("an empty group stays a directory instead of loading posts", async () => {
  const requests = [];
  const app = {
    getClient() {
      return {
        async requestData(path, data) {
          requests.push({ path, data });
          if (path === "/categories") {
            return {
              categories: [
                {
                  id: "fan-memes",
                  name: "i钱创作",
                  description: "大家给钱钱起的爱称、外号。",
                  node_type: "group",
                  visible: true,
                  order: 10,
                  count: 0,
                  children: []
                }
              ]
            };
          }
          return { items: [], total: 0, page: 1, has_more: false };
        }
      };
    }
  };
  const loaded = loadPage("../pages/category/category", { app });
  try {
    await loaded.page.onLoad({ category: "fan-memes" });
    assert.equal(loaded.page.data.isGroup, true);
    assert.deepEqual(loaded.page.data.children, []);
    assert.equal(requests.filter(item => item.path === "/posts").length, 0);
  } finally {
    loaded.restore();
  }
});

test("legacy roster links return to the i钱创作 directory", async () => {
  const requests = [];
  const app = {
    getClient() {
      return {
        async requestData(path, data) {
          requests.push({ path, data });
          if (path === "/categories") return { categories };
          return { items: [], total: 0, page: 1, has_more: false };
        }
      };
    }
  };
  const loaded = loadPage("../pages/category/category", { app });
  try {
    await loaded.page.onLoad({ category: "qiancun-huaming" });
    assert.equal(loaded.page.data.categoryId, "fan-memes");
    assert.equal(loaded.page.data.isGroup, true);
    assert.equal(loaded.page.data.title, "i钱创作");
    assert.deepEqual(
      loaded.page.data.children.map(item => item.name),
      ["胖爪爪", "钱田村故事", "村长", "杨钱钱", "老猪", "花猪", "公公"]
    );
    assert.equal(requests.filter(item => item.path === "/posts").length, 0);
  } finally {
    loaded.restore();
  }
});

test("leaf category loads hot posts directly and keeps CP badges", async () => {
  const requests = [];
  const app = {
    getClient() {
      return {
        async requestData(path, data) {
          requests.push({ path, data });
          if (path === "/categories") return { categories };
          return {
            items: [
              {
                id: "p2",
                time_text: "今天",
                author: "比格钱钱",
                text: "萌钱互动",
                badges: [{ key: "mengqian_cp", label: "萌钱CP" }],
                counts: {}
              }
            ],
            total: 1,
            page: 1,
            has_more: false
          };
        }
      };
    }
  };
  const loaded = loadPage("../pages/category/category", { app });
  try {
    await loaded.page.onLoad({ category: "mengqian-interactions" });
    assert.equal(loaded.page.data.isGroup, false);
    const listRequest = requests.find(item => item.path === "/posts");
    assert.deepEqual(listRequest.data, {
      feed: "home",
      page: 1,
      page_size: 20,
      sort: "hot",
      category: "mengqian-interactions"
    });
    assert.equal(loaded.page.data.posts[0].badges[0].label, "萌钱CP");

    await loaded.page.changeSort({
      currentTarget: { dataset: { sort: "earliest" } }
    });
    const sortedRequest = requests[requests.length - 1];
    assert.equal(sortedRequest.path, "/posts");
    assert.equal(sortedRequest.data.sort, "earliest");
    assert.equal(sortedRequest.data.page, 1);

    loaded.page.onInput({ detail: { value: "官宣" } });
    await loaded.page.submitSearch();
    const searchRequest = requests[requests.length - 1];
    assert.equal(searchRequest.data.category, "mengqian-interactions");
    assert.equal(searchRequest.data.sort, "relevance");
  } finally {
    loaded.restore();
  }
});

test("homepage shares the current carousel image through both WeChat menus", async () => {
  const shareMenuCalls = [];
  const app = {
    getClient() {
      return {
        async requestData(path) {
          if (path === "/bootstrap") {
            return {
              categories,
              time_range: { min_date: "", max_date: "" },
              notice: ""
            };
          }
          if (path === "/featured") {
            return {
              items: [
                {
                  id: "first",
                  text: "第一张",
                  featured_media: {
                    type: "image",
                    thumb: "https://wx.example/first-thumb.jpg",
                    url: "https://wx.example/first.jpg"
                  }
                },
                {
                  id: "second",
                  text: "第二张",
                  featured_media: {
                    type: "image",
                    thumb: "https://wx.example/second-thumb.jpg",
                    url: "https://wx.example/second.jpg"
                  }
                }
              ]
            };
          }
          throw new Error("unexpected request: " + path);
        }
      };
    }
  };
  const loaded = loadPage("../pages/index/index", {
    app,
    wx: {
      showShareMenu(options) {
        shareMenuCalls.push(options);
      }
    }
  });
  try {
    await loaded.page.onLoad();
    assert.deepEqual(shareMenuCalls[0].menus, [
      "shareAppMessage",
      "shareTimeline"
    ]);
    loaded.page.onCarouselChange({ detail: { current: 1 } });
    assert.deepEqual(loaded.page.onShareAppMessage(), {
      title: "比格钱钱｜钱钱的快乐日常",
      path: "/pages/index/index",
      imageUrl: "https://wx.example/second.jpg"
    });
    assert.deepEqual(loaded.page.onShareTimeline(), {
      title: "比格钱钱｜钱钱的快乐日常",
      query: "",
      imageUrl: "https://wx.example/second.jpg"
    });
  } finally {
    loaded.restore();
  }
});

test("category and search pages share their current scope", async () => {
  const app = {
    getClient() {
      return {
        async requestData(path) {
          if (path === "/categories") return { categories };
          return {
            items: [
              {
                id: "p1",
                text: "纸尿裤",
                media: [
                  { type: "image", url: "https://wx.example/result.jpg" }
                ]
              }
            ],
            total: 1,
            page: 1,
            has_more: false
          };
        }
      };
    }
  };
  const category = loadPage("../pages/category/category", { app });
  try {
    await category.page.onLoad({ category: "memes" });
    assert.equal(category.page.onShareAppMessage().path, "/pages/category/category?category=memes");
    assert.equal(category.page.onShareTimeline().query, "category=memes");
    assert.equal(category.page.onShareAppMessage().title, "N宗罪｜比格钱钱");
  } finally {
    category.restore();
  }

  const search = loadPage("../pages/search/search", { app });
  try {
    await search.page.onLoad({
      q: "%E7%BA%B8%E5%B0%BF%E8%A3%A4",
      category: "meme%3Achishi",
      scopeName: "%E5%90%83%E5%B1%8E"
    });
    const message = search.page.onShareAppMessage();
    assert.match(message.path, /^\/pages\/search\/search\?/);
    assert.match(message.path, /category=meme%3Achishi/);
    assert.equal(message.imageUrl, "https://wx.example/result.jpg");
    assert.equal(search.page.onShareTimeline().query, message.path.split("?")[1]);
  } finally {
    search.restore();
  }
});

test("feed and detail pages share the current list and post", async () => {
  const post = {
    id: "42",
    text: "钱钱偷吃纸尿裤",
    is_long_text: false,
    original_url: "https://weibo.com/42/5001",
    media: [
      {
        type: "video",
        poster: "https://wx.example/poster.jpg",
        source: 0,
        video_index: 0
      }
    ],
    source: null,
    memes: [],
    counts: { likes: 1, reposts: 2, comments: 3 },
    time_text: "今天"
  };
  const app = {
    getClient() {
      return {
        async requestData(path) {
          if (path === "/posts") {
            return { items: [post], page: 1, has_more: false };
          }
          if (path === "/posts/42") return post;
          throw new Error("unexpected request: " + path);
        }
      };
    }
  };

  const feed = loadPage("../pages/feed/feed", { app });
  try {
    feed.page.onLoad({
      feed: "home",
      meme: "meme%3Achishi",
      title: "%E5%90%83%E5%B1%8E",
      grid: "1"
    });
    await new Promise(resolve => setTimeout(resolve, 0));
    const message = feed.page.onShareAppMessage();
    assert.equal(message.title, "吃屎｜比格钱钱");
    assert.match(message.path, /grid=1/);
    assert.equal(feed.page.onShareTimeline().query, message.path.split("?")[1]);
  } finally {
    feed.restore();
  }

  const detail = loadPage("../pages/detail/detail", { app });
  try {
    detail.page.onLoad({ id: "42" });
    await new Promise(resolve => setTimeout(resolve, 0));
    assert.deepEqual(detail.page.onShareAppMessage(), {
      title: "钱钱偷吃纸尿裤｜比格钱钱",
      path: "/pages/detail/detail?id=42",
      imageUrl: "https://wx.example/poster.jpg"
    });
    assert.equal(detail.page.onShareTimeline().query, "id=42");
  } finally {
    detail.restore();
  }
});
