const APP_SHARE_TITLE = "比格钱钱｜钱钱的快乐日常";
const BRAND_SUFFIX = "｜比格钱钱";

function httpsUrl(value) {
  const url = String(value || "").trim();
  if (url.startsWith("//")) return "https:" + url;
  if (url.startsWith("http://")) return "https://" + url.slice(7);
  return url;
}

function networkImage(value) {
  const url = httpsUrl(value);
  return /^https:\/\//i.test(url) ? url : "";
}

function compactText(value, maxLength) {
  const text = String(value || "")
    .replace(/\s+/g, " ")
    .trim();
  if (!text) return "";
  const limit = Math.max(1, Number(maxLength) || 24);
  return text.length > limit ? text.slice(0, limit) + "…" : text;
}

function encodeQuery(params) {
  const values = params || {};
  return Object.keys(values)
    .filter(key => {
      const value = values[key];
      return value !== undefined && value !== null && value !== "";
    })
    .map(
      key =>
        encodeURIComponent(key) + "=" + encodeURIComponent(String(values[key]))
    )
    .join("&");
}

function pagePath(basePath, query) {
  return query ? basePath + "?" + query : basePath;
}

function mediaItems(source) {
  if (Array.isArray(source)) return source;
  if (!source || typeof source !== "object") return [];
  if (Array.isArray(source.media) && source.media.length) return source.media;
  const items = [];
  (source.pics || []).forEach(pic => {
    if (pic) items.push({ type: "image", url: pic.url, thumb: pic.thumb });
  });
  if (source.video) {
    items.push({
      type: "video",
      poster: source.video.poster,
      thumb: source.video.poster
    });
  }
  return items;
}

function firstMediaImage(source) {
  const items = mediaItems(source);
  for (const item of items) {
    if (!item) continue;
    const candidate =
      item.type === "video"
        ? item.poster || item.thumb || item.url
        : item.url || item.thumb || item.poster;
    const image = networkImage(candidate);
    if (image) return image;
  }
  return "";
}

function firstPostImage(posts) {
  for (const post of posts || []) {
    const image = firstMediaImage(post);
    if (image) return image;
  }
  return "";
}

function appMessageCard(title, path, imageUrl) {
  const card = { title, path };
  if (imageUrl) card.imageUrl = imageUrl;
  return card;
}

function timelineCard(title, query, imageUrl) {
  const card = { title, query: query || "" };
  if (imageUrl) card.imageUrl = imageUrl;
  return card;
}

function enableShareMenu(wxApi) {
  const api = wxApi || (typeof wx !== "undefined" ? wx : null);
  if (!api || typeof api.showShareMenu !== "function") return false;
  api.showShareMenu({
    withShareTicket: false,
    menus: ["shareAppMessage", "shareTimeline"],
    fail() {}
  });
  return true;
}

function buildHomeShare(item) {
  const imageUrl = networkImage(
    item && (item.image || item.placeholder)
  );
  return {
    appMessage: appMessageCard(
      APP_SHARE_TITLE,
      "/pages/index/index",
      imageUrl
    ),
    timeline: timelineCard(APP_SHARE_TITLE, "", imageUrl)
  };
}

function buildCategoryShare(categoryId, title, posts) {
  const query = encodeQuery({ category: categoryId });
  const name = compactText(title, 20) || "分类";
  const imageUrl = firstPostImage(posts);
  return {
    appMessage: appMessageCard(
      name + BRAND_SUFFIX,
      pagePath("/pages/category/category", query),
      imageUrl
    ),
    timeline: timelineCard(name + BRAND_SUFFIX, query, imageUrl)
  };
}

function buildSearchShare(params, posts) {
  const values = params || {};
  const query = encodeQuery({
    q: values.query,
    category: values.category,
    scopeName: values.scopeName
  });
  const searchText = compactText(values.query, 18);
  const title =
    (searchText ? "搜索「" + searchText + "」" : "搜索微博") + BRAND_SUFFIX;
  const imageUrl = firstPostImage(posts);
  return {
    appMessage: appMessageCard(
      title,
      pagePath("/pages/search/search", query),
      imageUrl
    ),
    timeline: timelineCard(title, query, imageUrl)
  };
}

function buildFeedShare(params, posts) {
  const values = params || {};
  const feed = String(values.feed || "home");
  const titleText = compactText(values.title, 20) || "微博列表";
  const query = encodeQuery({
    feed,
    meme: values.meme,
    title: titleText === "微博列表" ? "" : titleText,
    grid: values.grid ? "1" : ""
  });
  const imageUrl = firstPostImage(posts);
  return {
    appMessage: appMessageCard(
      titleText + BRAND_SUFFIX,
      pagePath("/pages/feed/feed", query),
      imageUrl
    ),
    timeline: timelineCard(titleText + BRAND_SUFFIX, query, imageUrl)
  };
}

function buildDetailShare(post, media) {
  const value = post || {};
  const id = String(value.id || "");
  const query = encodeQuery({ id });
  const text = compactText(
    value.text || (value.source && value.source.text),
    24
  );
  const title = text ? text + BRAND_SUFFIX : "微博详情" + BRAND_SUFFIX;
  const imageUrl = firstMediaImage(
    Array.isArray(media) && media.length ? media : value
  );
  return {
    appMessage: appMessageCard(
      title,
      pagePath("/pages/detail/detail", query),
      imageUrl
    ),
    timeline: timelineCard(title, query, imageUrl)
  };
}

module.exports = {
  APP_SHARE_TITLE,
  BRAND_SUFFIX,
  buildCategoryShare,
  buildDetailShare,
  buildFeedShare,
  buildHomeShare,
  buildSearchShare,
  compactText,
  enableShareMenu,
  encodeQuery,
  firstMediaImage,
  httpsUrl,
  networkImage
};
