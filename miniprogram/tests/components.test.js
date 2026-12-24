const test = require("node:test");
const assert = require("node:assert/strict");

function loadComponent(relativePath) {
  const resolved = require.resolve(relativePath);
  const previous = global.Component;
  let definition;
  global.Component = value => {
    definition = value;
  };
  try {
    delete require.cache[resolved];
    require(resolved);
    return definition;
  } finally {
    global.Component = previous;
    delete require.cache[resolved];
  }
}

function instance(definition, properties) {
  const context = {
    properties: {},
    data: JSON.parse(JSON.stringify(definition.data || {})),
    events: [],
    setData(patch, callback) {
      Object.entries(patch).forEach(([key, value]) => {
        const match = key.match(/^items\[(\d+)\]\.(.+)$/);
        if (match) {
          const item = this.data.items[Number(match[1])];
          if (item) item[match[2]] = value;
          return;
        }
        this.data[key] = value;
      });
      if (callback) callback();
    },
    triggerEvent(name, detail) {
      this.events.push({ name, detail });
    }
  };
  Object.entries(definition.properties || {}).forEach(([key, spec]) => {
    context.properties[key] =
      properties && Object.prototype.hasOwnProperty.call(properties, key)
        ? properties[key]
        : spec.value;
  });
  Object.entries(definition.methods || {}).forEach(([key, fn]) => {
    context[key] = fn.bind(context);
  });
  return context;
}

function galleryInstance(media, properties) {
  const definition = loadComponent("../components/media-gallery/media-gallery");
  const context = instance(definition, {
    media,
    postId: "42",
    originalUrl: "https://weibo.com/42/5001",
    ...(properties || {})
  });
  definition.observers.media.call(context, context.properties.media);
  return context;
}

test("post-card renders summary and exposes ordered mixed media", () => {
  const definition = loadComponent("../components/post-card/post-card");
  const context = instance(definition, {
    post: {
      id: "42",
      time_text: "2026-12-15 10:00",
      author: "比格钱钱",
      text: "一段摘要",
      truncated: true,
      counts: { likes: 1, reposts: 2, comments: 3 },
      badges: [{ key: "mengqian_cp", label: "萌钱CP" }],
      media: [
        { type: "image", thumb: "a" },
        { type: "video", poster: "b" }
      ]
    }
  });

  definition.methods.syncPost.call(context, context.properties.post);

  assert.equal(context.data.displayText, "一段摘要…");
  assert.equal(context.data.isTruncated, true);
  assert.equal(context.data.media.length, 2);
  assert.equal(context.data.media[1].type, "video");
  assert.equal(context.data.badges[0].label, "萌钱CP");
});

test("post-card opens the matching detail page from the shared card action", () => {
  const definition = loadComponent("../components/post-card/post-card");
  const context = instance(definition, {
    post: {
      id: "42",
      time_text: "2026-12-15 10:00",
      author: "比格钱钱",
      text: "一段摘要",
      counts: { likes: 1, reposts: 2, comments: 3 }
    }
  });
  const previousWx = global.wx;
  const urls = [];
  global.wx = {
    navigateTo(options) {
      urls.push(options.url);
    }
  };
  try {
    context.openDetail();
  } finally {
    global.wx = previousWx;
  }

  assert.deepEqual(urls, ["/pages/detail/detail?id=42"]);
});

test("media gallery opens an image directly in native full-screen preview", () => {
  const context = galleryInstance([
    { type: "image", thumb: "https://img.example/1-thumb.jpg", url: "https://img.example/1-full.jpg" },
    { type: "image", thumb: "https://img.example/2-thumb.jpg", url: "https://img.example/2-full.jpg" }
  ]);
  const previousWx = global.wx;
  const calls = [];
  global.wx = {
    previewImage(options) {
      calls.push(options);
    }
  };
  try {
    context.openMedia({ currentTarget: { dataset: { index: 1 } } });
  } finally {
    global.wx = previousWx;
  }

  assert.deepEqual(calls, [{
    current: "https://img.example/2-full.jpg",
    urls: [
      "https://img.example/1-full.jpg",
      "https://img.example/2-full.jpg"
    ],
    showmenu: true
  }]);
});

test("detail galleries swipe pure images in place and open native preview from the active image", () => {
  const context = galleryInstance(
    [
      { type: "image", thumb: "https://img.example/1.jpg" },
      { type: "image", thumb: "https://img.example/2.jpg" },
      { type: "image", thumb: "https://img.example/3.jpg" }
    ],
    { inlineSwipe: true, maxWidthRpx: 702 }
  );
  const previousWx = global.wx;
  const calls = [];
  global.wx = {
    previewImage(options) {
      calls.push(options);
    }
  };
  try {
    assert.equal(context.data.inlineGallery, true);
    assert.equal(context.data.currentLabel, "1 / 3");
    assert.equal(context.data.inlineItems[0].active, true);

    context.onSwiperChange({ detail: { current: 1 } });
    assert.equal(context.data.currentIndex, 1);
    assert.equal(context.data.currentLabel, "2 / 3");
    assert.equal(context.data.inlineItems[1].active, true);
    assert.deepEqual(
      context.data.swiperDots.map(item => item.active),
      [false, true, false]
    );

    context.tapInlineMedia({ currentTarget: { dataset: { index: 2 } } });
    assert.equal(context.data.currentIndex, 2);
    assert.equal(calls.length, 0);

    context.tapInlineMedia({ currentTarget: { dataset: { index: 2 } } });
    assert.equal(calls.length, 1);
    assert.equal(calls[0].current, "https://img.example/3.jpg");
    assert.deepEqual(calls[0].urls, [
      "https://img.example/1.jpg",
      "https://img.example/2.jpg",
      "https://img.example/3.jpg"
    ]);
  } finally {
    global.wx = previousWx;
  }
});

test("detail media updates only the active indicator state while swiping", () => {
  const context = galleryInstance(
    Array.from({ length: 6 }, (_, index) => ({
      type: "image",
      thumb: "https://img.example/" + (index + 1) + ".jpg"
    })),
    { inlineSwipe: true }
  );

  assert.equal(context.data.currentLabel, "1 / 6");
  assert.deepEqual(
    context.data.swiperDots.map(item => item.active),
    [true, false, false, false, false, false]
  );

  context.onSwiperChange({ detail: { current: 4 } });
  assert.equal(context.data.currentIndex, 4);
  assert.equal(context.data.currentLabel, "5 / 6");
  assert.equal(context.data.swiperDots.length, 6);
  assert.deepEqual(
    context.data.swiperDots.map(item => item.active),
    [false, false, false, false, true, false]
  );
});

test("single media updates its frame after the image dimensions load", () => {
  const context = galleryInstance(
    [{ type: "image", thumb: "https://img.example/tall.jpg" }],
    { maxWidthRpx: 702 }
  );

  assert.equal(context.data.inlineGallery, false);
  assert.equal(context.data.layoutStyle, "width:702rpx;height:936rpx;");
  context.onImageLoad({ detail: { width: 1080, height: 1920 } });
  assert.equal(context.data.layoutStyle, "width:540rpx;height:960rpx;");
});

test("media gallery resolves mixed videos and opens one native preview", async () => {
  const context = galleryInstance([
    { type: "image", thumb: "https://img.example/1-full.jpg" },
    {
      type: "video",
      poster: "https://img.example/video.jpg",
      source: 1,
      video_index: 2
    },
    { type: "image", thumb: "https://img.example/3-full.jpg" }
  ]);
  const previousWx = global.wx;
  const previousGetApp = global.getApp;
  const calls = [];
  const requests = [];
  global.wx = {
    previewMedia(options) {
      calls.push(options);
    }
  };
  global.getApp = () => ({
    getClient() {
      return {
        requestData(path, data) {
          requests.push({ path, data });
          return Promise.resolve({
            url: "https://video.example/source.mp4",
            poster: "//img.example/video-480.jpg"
          });
        }
      };
    }
  });
  try {
    await context.openMedia({ currentTarget: { dataset: { index: 1 } } });
  } finally {
    global.wx = previousWx;
    global.getApp = previousGetApp;
  }

  assert.deepEqual(requests, [{
    path: "/posts/42/video",
    data: { source: 1, video_index: 2 }
  }]);
  assert.deepEqual(calls, [{
    sources: [
      { url: "https://img.example/1-full.jpg", type: "image" },
      {
        url: "https://video.example/source.mp4",
        type: "video",
        poster: "https://img.example/video.jpg"
      },
      { url: "https://img.example/3-full.jpg", type: "image" }
    ],
    current: 1,
    showmenu: true
  }]);
  assert.equal(context.data.previewItems[1].opening, false);
});

test("media gallery keeps image preview available when a sibling video fails", async () => {
  const context = galleryInstance([
    { type: "image", thumb: "https://img.example/1-full.jpg" },
    { type: "video", poster: "https://img.example/video.jpg" }
  ]);
  const previousWx = global.wx;
  const previousGetApp = global.getApp;
  const calls = [];
  global.wx = {
    previewMedia(options) {
      calls.push(options);
    }
  };
  global.getApp = () => ({
    getClient() {
      return {
        requestData() {
          return Promise.reject(new Error("视频解析失败"));
        }
      };
    }
  });
  try {
    await context.openMedia({ currentTarget: { dataset: { index: 0 } } });
  } finally {
    global.wx = previousWx;
    global.getApp = previousGetApp;
  }

  assert.deepEqual(calls, [{
    sources: [{ url: "https://img.example/1-full.jpg", type: "image" }],
    current: 0,
    showmenu: true
  }]);
});

test("media gallery leaves the page and offers the original link when the clicked video fails", async () => {
  const context = galleryInstance([
    { type: "video", poster: "https://img.example/video.jpg" }
  ]);
  const previousWx = global.wx;
  const previousGetApp = global.getApp;
  const modals = [];
  const clipboard = [];
  global.wx = {
    previewMedia() {
      throw new Error("should not open");
    },
    showModal(options) {
      modals.push(options);
    },
    setClipboardData(options) {
      clipboard.push(options);
    }
  };
  global.getApp = () => ({
    getClient() {
      return {
        requestData() {
          return Promise.reject(new Error("视频解析失败"));
        }
      };
    }
  });
  try {
    await context.openMedia({ currentTarget: { dataset: { index: 0 } } });
    modals[0].success({ confirm: true });
  } finally {
    global.wx = previousWx;
    global.getApp = previousGetApp;
  }

  assert.equal(modals.length, 1);
  assert.equal(modals[0].title, "媒体暂不可用");
  assert.deepEqual(clipboard, [{ data: "https://weibo.com/42/5001" }]);
  assert.equal(context.data.previewItems[0].opening, false);
});
