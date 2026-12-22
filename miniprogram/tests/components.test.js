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

test("media-viewer closes directly from an image without a second preview layer", () => {
  const definition = loadComponent("../components/media-viewer/media-viewer");
  const context = instance(definition, {
    media: [{ type: "image", thumb: "a", url: "a-large" }],
    currentIndex: 0
  });
  context.data.items = [{ type: "image", thumb: "a", url: "a-large" }];

  context.close();

  assert.deepEqual(context.events, [{ name: "close", detail: undefined }]);
});

test("media-viewer pauses the previous video when the user swipes away", () => {
  const definition = loadComponent("../components/media-viewer/media-viewer");
  const context = instance(definition, {
    postId: "42",
    media: [
      { type: "video", poster: "a", source: 0, video_index: 0 },
      { type: "image", thumb: "b" }
    ],
    currentIndex: 0
  });
  context.data.items = [
    {
      type: "video",
      resolvedUrl: "https://video.example/a.mp4",
      poster: "a",
      source: 0,
      video_index: 0
    },
    { type: "image", thumb: "b" }
  ];
  context.data.activeIndex = 0;

  const previousWx = global.wx;
  const calls = [];
  global.wx = {
    createVideoContext(id) {
      return {
        pause() {
          calls.push(["pause", id]);
        },
        play() {
          calls.push(["play", id]);
        }
      };
    }
  };
  try {
    context.onSwiperChange({ detail: { current: 1 } });
  } finally {
    global.wx = previousWx;
  }

  assert.deepEqual(calls, [["pause", "viewer-video-0"]]);
  assert.equal(context.data.activeIndex, 1);
});

test("media-viewer resolves only the clicked video index and then plays it", async () => {
  const definition = loadComponent("../components/media-viewer/media-viewer");
  const context = instance(definition, {
    postId: "42",
    media: [
      { type: "image", thumb: "a" },
      { type: "video", poster: "b", source: 1, video_index: 0 }
    ],
    currentIndex: 1
  });
  context.data.items = [
    { type: "image", thumb: "a" },
    {
      type: "video",
      resolvedUrl: "",
      loading: false,
      error: "",
      poster: "b",
      source: 1,
      video_index: 0
    }
  ];
  context.data.activeIndex = 1;

  const previousWx = global.wx;
  const previousGetApp = global.getApp;
  const calls = [];
  let request;
  global.wx = {
    createVideoContext(id) {
      return {
        pause() {
          calls.push(["pause", id]);
        },
        play() {
          calls.push(["play", id]);
        }
      };
    }
  };
  global.getApp = () => ({
    getClient() {
      return {
        requestData(path, data) {
          request = { path, data };
          return Promise.resolve({
            url: "https://f.video.weibocdn.com/second.mp4",
            poster: "b"
          });
        }
      };
    }
  });

  try {
    context.playVideo(1);
    await new Promise(resolve => setTimeout(resolve, 0));
  } finally {
    global.wx = previousWx;
    global.getApp = previousGetApp;
  }

  assert.equal(request.path, "/posts/42/video");
  assert.deepEqual(request.data, { source: 1, video_index: 0 });
  assert.equal(
    context.data.items[1].resolvedUrl,
    "https://f.video.weibocdn.com/second.mp4"
  );
  assert.deepEqual(calls, [["play", "viewer-video-1"]]);
});

test("media-viewer does not start a video that finished loading after a swipe", async () => {
  const definition = loadComponent("../components/media-viewer/media-viewer");
  const context = instance(definition, {
    postId: "42",
    media: [
      { type: "video", poster: "a", source: 0, video_index: 0 },
      { type: "image", thumb: "b" }
    ],
    currentIndex: 0
  });
  context.data.items = [
    {
      type: "video",
      resolvedUrl: "",
      loading: false,
      error: "",
      poster: "a",
      source: 0,
      video_index: 0
    },
    { type: "image", thumb: "b" }
  ];
  context.data.activeIndex = 0;

  const previousWx = global.wx;
  const previousGetApp = global.getApp;
  const calls = [];
  let finish;
  global.wx = {
    createVideoContext(id) {
      return {
        pause() {
          calls.push(["pause", id]);
        },
        play() {
          calls.push(["play", id]);
        }
      };
    }
  };
  global.getApp = () => ({
    getClient() {
      return {
        requestData() {
          return new Promise(resolve => {
            finish = resolve;
          });
        }
      };
    }
  });

  try {
    context.playVideo(0);
    context.onSwiperChange({ detail: { current: 1 } });
    finish({
      url: "https://f.video.weibocdn.com/late.mp4",
      poster: "a"
    });
    await new Promise(resolve => setTimeout(resolve, 0));
  } finally {
    global.wx = previousWx;
    global.getApp = previousGetApp;
  }

  assert.equal(
    context.data.items[0].resolvedUrl,
    "https://f.video.weibocdn.com/late.mp4"
  );
  assert.deepEqual(calls, []);
});
