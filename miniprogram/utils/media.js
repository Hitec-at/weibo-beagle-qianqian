const PREVIEW_LIMIT = 9;
const DEFAULT_MAX_WIDTH_RPX = 702;
const SINGLE_MAX_HEIGHT_RPX = 960;
const GRID_GAP_RPX = 8;

function numberOr(value, fallback) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}

function normaliseItem(item, index) {
  const value = item || {};
  const type = value.type === "video" ? "video" : "image";
  const origin =
    value.origin || (numberOr(value.source, 0) === 1 ? "source" : "self");
  const source = numberOr(
    value.source,
    origin === "source" ? 1 : 0
  );
  return {
    ...value,
    key: value.key || origin + "-" + type + "-" + index,
    index: numberOr(value.index, index),
    type,
    origin,
    source,
    video_index: numberOr(value.video_index, 0),
    thumb: value.thumb || value.poster || value.url || "",
    poster: value.poster || value.thumb || ""
  };
}

function normaliseMedia(post) {
  const value = post || {};
  if (Array.isArray(value.media) && value.media.length) {
    return value.media.map(normaliseItem);
  }

  const items = [];
  (value.pics || []).forEach((pic, index) => {
    const image = normaliseItem(
      {
        type: "image",
        origin: "self",
        source: 0,
        thumb: pic.thumb || pic.url || "",
        url: pic.url || pic.thumb || ""
      },
      index
    );
    if (image.thumb || image.url) items.push(image);
  });

  if (value.video) {
    const source = numberOr(value.video.source, 0);
    items.push(
      normaliseItem(
        {
          type: "video",
          origin: source === 1 ? "source" : "self",
          source,
          video_index: 0,
          poster: value.video.poster || "",
          page_url: value.video.page_url || ""
        },
        items.length
      )
    );
  }
  return items;
}

function buildPreview(media, limit) {
  const values = Array.isArray(media) ? media : [];
  const max = numberOr(limit, PREVIEW_LIMIT);
  const size = max > 0 ? Math.max(1, Math.floor(max)) : PREVIEW_LIMIT;
  const hiddenCount = Math.max(0, values.length - size);
  const items = values.slice(0, size).map((item, index) => ({
    ...item,
    showMore: hiddenCount > 0 && index === size - 1,
    hiddenCount: hiddenCount > 0 && index === size - 1 ? hiddenCount : 0
  }));
  return { items, hiddenCount };
}

function gridClass(media) {
  const count = Array.isArray(media) ? media.length : 0;
  if (count <= 1) return "single";
  if (count === 2 || count === 4) return "two";
  return "three";
}

function positionLabel(index, total) {
  const count = Math.max(0, numberOr(total, 0));
  if (!count) return "";
  const current = Math.min(Math.max(0, numberOr(index, 0)), count - 1);
  return current + 1 + " / " + count;
}

function positiveNumber(value) {
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : 0;
}

function singleFrame(width, height, maxWidth, maxHeight) {
  const available = positiveNumber(maxWidth) || DEFAULT_MAX_WIDTH_RPX;
  const ceiling = positiveNumber(maxHeight) || SINGLE_MAX_HEIGHT_RPX;
  const naturalWidth = positiveNumber(width);
  const naturalHeight = positiveNumber(height);
  const ratio =
    naturalWidth && naturalHeight ? naturalWidth / naturalHeight : 3 / 4;

  let frameWidth = available;
  let frameHeight = frameWidth / ratio;
  if (frameHeight > ceiling) {
    frameHeight = ceiling;
    frameWidth = ceiling * ratio;
  }
  return {
    width: Math.round(frameWidth),
    height: Math.round(frameHeight)
  };
}

function layoutStyle(frame) {
  const value = frame || {};
  const width = positiveNumber(value.width) || DEFAULT_MAX_WIDTH_RPX;
  const height =
    positiveNumber(value.height) ||
    Math.round((width * 4) / 3);
  return "width:" + width + "rpx;height:" + height + "rpx;";
}

function gridTileHeight(media, maxWidth) {
  const available = positiveNumber(maxWidth) || DEFAULT_MAX_WIDTH_RPX;
  const columns = gridClass(media) === "three" ? 3 : 2;
  const tileWidth = (available - GRID_GAP_RPX * (columns - 1)) / columns;
  return Math.round((tileWidth * 4) / 3);
}

module.exports = {
  PREVIEW_LIMIT,
  SINGLE_MAX_HEIGHT_RPX,
  normaliseMedia,
  buildPreview,
  gridClass,
  gridTileHeight,
  layoutStyle,
  positionLabel,
  singleFrame
};
