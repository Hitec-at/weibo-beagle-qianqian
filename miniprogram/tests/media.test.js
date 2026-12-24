const test = require("node:test");
const assert = require("node:assert/strict");
const {
  normaliseMedia,
  buildPreview,
  gridClass,
  gridTileHeight,
  layoutStyle,
  positionLabel,
  singleFrame
} = require("../utils/media");

test("normaliseMedia preserves mixed image and video order", () => {
  const media = normaliseMedia({
    media: [
      { type: "image", thumb: "pic-1", url: "pic-1-large" },
      {
        type: "video",
        source: 0,
        video_index: 1,
        poster: "video-cover"
      },
      {
        type: "image",
        origin: "source",
        source: 1,
        thumb: "pic-2"
      }
    ]
  });

  assert.equal(media.length, 3);
  assert.deepEqual(
    media.map(item => item.type),
    ["image", "video", "image"]
  );
  assert.equal(media[1].video_index, 1);
  assert.equal(media[1].poster, "video-cover");
  assert.equal(media[1].thumb, "video-cover");
  assert.equal(media[2].origin, "source");
  assert.equal(media[2].source, 1);
});

test("normaliseMedia falls back to legacy pics and video fields", () => {
  const media = normaliseMedia({
    pics: [
      { thumb: "t1", url: "u1" },
      { thumb: "t2", url: "u2" }
    ],
    video: {
      source: 1,
      poster: "cover",
      page_url: "https://video.weibo.com/show?fid=demo"
    }
  });

  assert.deepEqual(
    media.map(item => item.type),
    ["image", "image", "video"]
  );
  assert.equal(media[2].origin, "source");
  assert.equal(media[2].source, 1);
});

test("preview keeps the original order and exposes hidden count", () => {
  const media = Array.from({ length: 11 }, (_, index) => ({
    key: "item-" + index,
    type: "image",
    thumb: "thumb-" + index
  }));
  const preview = buildPreview(media);

  assert.equal(preview.items.length, 9);
  assert.equal(preview.hiddenCount, 2);
  assert.equal(preview.items[0].thumb, "thumb-0");
  assert.equal(preview.items[8].showMore, true);
  assert.equal(preview.items[8].hiddenCount, 2);
  assert.equal(preview.items[7].showMore, false);
});

test("grid class follows the Weibo-like tile layout", () => {
  assert.equal(gridClass([]), "single");
  assert.equal(gridClass([{}]), "single");
  assert.equal(gridClass([{}, {}]), "two");
  assert.equal(gridClass([{}, {}, {}]), "three");
  assert.equal(gridClass([{}, {}, {}, {}]), "two");
  assert.equal(gridClass([{}, {}, {}, {}, {}]), "three");
});

test("position label stays within the media range", () => {
  assert.equal(positionLabel(0, 3), "1 / 3");
  assert.equal(positionLabel(5, 3), "3 / 3");
  assert.equal(positionLabel(-1, 3), "1 / 3");
  assert.equal(positionLabel(0, 0), "");
});

test("single media keeps its natural ratio and caps tall images at 960rpx", () => {
  assert.deepEqual(singleFrame(810, 1080, 650), {
    width: 650,
    height: 867
  });
  assert.deepEqual(singleFrame(1080, 1920, 702), {
    width: 540,
    height: 960
  });
  assert.deepEqual(singleFrame(1600, 1200, 702), {
    width: 702,
    height: 527
  });
  assert.equal(
    layoutStyle({ width: 540, height: 960 }),
    "width:540rpx;height:960rpx;"
  );
});

test("multi-image tiles stay in 3:4 frames for two and three columns", () => {
  assert.equal(gridTileHeight([{}, {}], 650), 428);
  assert.equal(gridTileHeight([{}, {}, {}, {}], 650), 428);
  assert.equal(gridTileHeight([{}, {}, {}], 650), 282);
  assert.equal(gridTileHeight([{}, {}, {}, {}, {}], 702), 305);
});
