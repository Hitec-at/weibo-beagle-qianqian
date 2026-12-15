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

function decodeOption(value) {
  const raw = value == null ? "" : String(value);
  try {
    return decodeURIComponent(raw);
  } catch (error) {
    return raw;
  }
}

function visibleItems(items) {
  return (items || [])
    .filter(item => item && item.visible !== false)
    .slice()
    .sort((left, right) => Number(left.order || 0) - Number(right.order || 0));
}

function normaliseCategory(node) {
  const name = String((node && node.name) || "");
  return Object.assign({}, node, {
    name,
    mark: name ? name.slice(0, 1) : "",
    children: visibleItems(node && node.children).map(normaliseChild)
  });
}

function normaliseChild(node) {
  const name = String((node && node.name) || "");
  return Object.assign({}, node, {
    name,
    mark: name ? name.slice(0, 1) : ""
  });
}

function visibleCategories(categories) {
  return visibleItems(categories).map(normaliseCategory);
}

function findCategory(categories, categoryId) {
  const target = String(categoryId || "");
  if (!target) return null;
  const roots = visibleCategories(categories);
  for (let rootIndex = 0; rootIndex < roots.length; rootIndex += 1) {
    const root = roots[rootIndex];
    if (root.id === target) {
      return { node: root, parent: null };
    }
    const children = root.children || [];
    for (let childIndex = 0; childIndex < children.length; childIndex += 1) {
      const child = children[childIndex];
      if (child.id === target) {
        return { node: child, parent: root };
      }
    }
  }
  return null;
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
  if (!compact) return "钱钱经典图";
  return compact.length > 24 ? compact.slice(0, 24) + "…" : compact;
}

function selectFeaturedImages(posts, limit) {
  const max = Math.max(1, Number(limit) || 5);
  const seen = {};
  const result = [];
  (posts || []).forEach(post => {
    if (!post || !post.id || post.is_video) return;
    if (seen[post.id]) return;
    const pics = Array.isArray(post.pics) ? post.pics : [];
    if (!pics.length) return;
    const first = pics[0] || {};
    const image = first.thumb || first.url || "";
    if (!image) return;
    seen[post.id] = true;
    result.push({
      id: String(post.id),
      image,
      caption: featuredCaption(post.text),
      timeText: String(post.time_text || ""),
      likes: Number((post.counts && post.counts.likes) || 0)
    });
  });
  return result.slice(0, max);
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
  selectFeaturedImages,
  visibleCategories
};
