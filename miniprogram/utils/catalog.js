const LIST_SORTS = [
  { value: "hot", label: "热门" },
  { value: "latest", label: "最新" },
  { value: "earliest", label: "最早" }
];

const SEARCH_SORTS = [
  { value: "relevance", label: "相关度" },
  { value: "hot", label: "热门" },
  { value: "latest", label: "最新" },
  { value: "earliest", label: "最早" }
];

const LEGACY_CATEGORY_IDS = {
  "qiancun-huaming": "fan-memes"
};

function decodeOption(value) {
  const raw = value == null ? "" : String(value);
  try {
    return decodeURIComponent(raw);
  } catch (error) {
    return raw;
  }
}

function resolveCategoryId(categoryId) {
  const value = String(categoryId || "");
  return LEGACY_CATEGORY_IDS[value] || value;
}

function visibleItems(items) {
  return (items || [])
    .filter(item => item && item.visible !== false)
    .slice()
    .sort((left, right) => Number(left.order || 0) - Number(right.order || 0));
}

function normaliseNode(node) {
  const name = String((node && node.name) || "");
  const normalised = Object.assign({}, node, {
    name,
    children: visibleItems(node && node.children).map(normaliseNode)
  });
  return normalised;
}

function visibleCategories(categories) {
  return visibleItems(categories).map(normaliseNode);
}

function findCategory(categories, categoryId) {
  const target = resolveCategoryId(categoryId);
  if (!target) return null;
  function visit(nodes, parent) {
    for (let index = 0; index < nodes.length; index += 1) {
      const node = nodes[index];
      if (node.id === target) {
        return { node, parent };
      }
      const nested = visit(node.children || [], node);
      if (nested) {
        return nested;
      }
    }
    return null;
  }
  return visit(visibleCategories(categories), null);
}

function hasSort(sorts, value) {
  return sorts.some(item => item.value === value);
}

function buildListRequest(options) {
  const params = options || {};
  const sort = hasSort(LIST_SORTS, params.sort) ? params.sort : "hot";
  const data = {
    feed: "home",
    page: Math.max(1, Number(params.page) || 1),
    page_size: Math.max(1, Math.min(20, Number(params.pageSize) || 20)),
    sort
  };
  if (params.category) data.category = String(params.category);
  return { path: "/posts", data };
}

function buildSearchRequest(options) {
  const params = options || {};
  const sort = hasSort(SEARCH_SORTS, params.sort) ? params.sort : "relevance";
  const data = {
    q: String(params.query || "").trim(),
    page: Math.max(1, Number(params.page) || 1),
    page_size: Math.max(1, Math.min(20, Number(params.pageSize) || 20)),
    sort
  };
  if (params.category) data.category = String(params.category);
  return { path: "/search", data };
}

function buildSearchPageUrl(options) {
  const params = options || {};
  const parts = [];
  const query = String(params.query || "").trim();
  if (query) parts.push("q=" + encodeURIComponent(query));
  if (params.category) {
    parts.push("category=" + encodeURIComponent(params.category));
  }
  if (params.scopeName) {
    parts.push("scopeName=" + encodeURIComponent(params.scopeName));
  }
  return "/pages/search/search" + (parts.length ? "?" + parts.join("&") : "");
}

function buildCategoryPageUrl(categoryId) {
  return (
    "/pages/category/category?category=" +
    encodeURIComponent(String(categoryId || ""))
  );
}

function featuredCaption(text) {
  const compact = String(text || "")
    .replace(/\s+/g, " ")
    .trim();
  if (!compact) return "精选微博";
  return compact.length > 24 ? compact.slice(0, 24) + "…" : compact;
}

function normaliseFeaturedItems(items, limit) {
  const max = Math.max(1, Number(limit) || 5);
  const seen = {};
  const result = [];
  (items || []).forEach(post => {
    if (!post || !post.id || seen[post.id] || result.length >= max) return;
    if (seen[post.id]) return;
    const media = post.featured_media || {};
    const type = media.type === "video" ? "video" : "image";
    const image =
      type === "video"
        ? media.poster || media.thumb || ""
        : media.url || media.thumb || "";
    if (!image) return;
    seen[post.id] = true;
    result.push({
      id: String(post.id),
      type,
      image,
      placeholder:
        type === "video"
          ? media.poster || media.thumb || image
          : media.thumb || image,
      caption: featuredCaption(post.text),
      timeText: String(post.time_text || ""),
      likes: Number((post.counts && post.counts.likes) || 0),
      media: {
        source: Number(media.source || 0),
        video_index: Number(media.video_index || 0),
        poster: media.poster || media.thumb || ""
      },
      videoUrl: "",
      videoLoading: false
    });
  });
  return result;
}

module.exports = {
  LIST_SORTS,
  SEARCH_SORTS,
  buildCategoryPageUrl,
  buildListRequest,
  buildSearchPageUrl,
  buildSearchRequest,
  decodeOption,
  findCategory,
  normaliseFeaturedItems,
  resolveCategoryId,
  visibleCategories
};
