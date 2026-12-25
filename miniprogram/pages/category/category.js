const app = getApp();
const {
  LIST_SORTS,
  SEARCH_SORTS,
  buildCategoryPageUrl,
  buildListRequest,
  buildSearchRequest,
  decodeOption,
  findCategory,
  resolveCategoryId
} = require("../../utils/catalog");
const {
  buildCategoryShare,
  enableShareMenu
} = require("../../utils/share");

Page({
  data: {
    categoryId: "",
    title: "分类",
    description: "",
    isGroup: false,
    children: [],
    query: "",
    activeQuery: "",
    searchPlaceholder: "在本分类内搜索",
    loading: true,
    loadingMore: false,
    error: "",
    posts: [],
    total: 0,
    page: 1,
    hasMore: false,
    sort: "hot",
    sorts: LIST_SORTS
  },

  onLoad(options) {
    enableShareMenu();
    const categoryId = resolveCategoryId(
      decodeOption((options && options.category) || "")
    );
    this._requestSeq = 0;
    this.setData({ categoryId });
    return this.loadCategory();
  },

  onPullDownRefresh() {
    this.loadCategory().finally(() => wx.stopPullDownRefresh());
  },

  onReachBottom() {
    if (this.data.loading || this.data.loadingMore || !this.data.hasMore) return;
    if (this.data.isGroup && !this.data.activeQuery) return;
    this.loadPosts(this.data.page + 1, true);
  },

  async loadCategory() {
    this._requestSeq = Number(this._requestSeq || 0) + 1;
    this.setData({ loading: true, error: "" });
    try {
      const data = await app.getClient().requestData("/categories");
      const found = findCategory(data.categories || [], this.data.categoryId);
      if (!found) throw new Error("分类不存在");
      const node = found.node;
      const children = Array.isArray(node.children) ? node.children : [];
      const isGroup =
        node.node_type === "group" ||
        (node.node_type == null && children.length > 0);
      const title = String(node.name || "分类");
      this.setData({
        title,
        description: node.description || "",
        isGroup,
        children,
        query: "",
        activeQuery: "",
        searchPlaceholder: "在" + title + "内搜索",
        sort: "hot",
        sorts: LIST_SORTS,
        posts: [],
        total: 0,
        page: 1,
        hasMore: false,
      });
      wx.setNavigationBarTitle({ title });
      if (!isGroup) await this.loadPosts(1, false);
    } catch (error) {
      this.setData({
        error: error.message || "分类加载失败",
        posts: [],
        children: [],
        isGroup: false
      });
    } finally {
      this.setData({ loading: false });
    }
  },

  onInput(event) {
    this.setData({
      query: event.detail.value || "",
      error: ""
    });
  },

  submitSearch() {
    const query = String(this.data.query || "").trim();
    if (!query) {
      this.clearSearch();
      return;
    }
    this.setData({
      query,
      activeQuery: query,
      sort: "relevance",
      sorts: SEARCH_SORTS,
      error: ""
    });
    return this.loadPosts(1, false);
  },

  clearSearch() {
    const wasSearching = Boolean(this.data.activeQuery);
    this.setData({
      query: "",
      activeQuery: "",
      sort: "hot",
      sorts: LIST_SORTS,
      error: ""
    });
    if (!this.data.isGroup) {
      return this.loadPosts(1, false);
    } else {
      this._requestSeq += 1;
      this.setData({
        posts: [],
        total: 0,
        page: 1,
        hasMore: false,
        loading: false,
        loadingMore: false
      });
      if (wasSearching) {
        wx.pageScrollTo({ scrollTop: 0, duration: 200 });
      }
    }
  },

  changeSort(event) {
    const sort = event.currentTarget.dataset.sort;
    if (!sort || sort === this.data.sort) return;
    this.setData({ sort });
    return this.loadPosts(1, false);
  },

  async loadPosts(page, append) {
    const isSearch = Boolean(this.data.activeQuery);
    if (!isSearch && this.data.isGroup) return;
    const request = isSearch
      ? buildSearchRequest({
          query: this.data.activeQuery,
          category: this.data.categoryId,
          sort: this.data.sort,
          page,
          pageSize: 20
        })
      : buildListRequest({
          category: this.data.categoryId,
          sort: this.data.sort,
          page,
          pageSize: 20
        });
    const seq = ++this._requestSeq;
    this.setData(
      append
        ? { loadingMore: true, error: "" }
        : { loading: true, error: "", posts: append ? this.data.posts : [], hasMore: false }
    );
    try {
      const data = await app.getClient().requestData(request.path, request.data);
      if (seq !== this._requestSeq) return;
      const items = Array.isArray(data.items) ? data.items : [];
      const nextPosts = append ? this.data.posts.concat(items) : items;
      const nextSorts = isSearch && Array.isArray(data.sorts) && data.sorts.length
        ? data.sorts
        : (isSearch ? SEARCH_SORTS : LIST_SORTS);
      this.setData({
        posts: nextPosts,
        total: Number(data.total || 0),
        page: Number(data.page || page),
        hasMore: Boolean(data.has_more),
        sorts: nextSorts
      });
    } catch (error) {
      if (seq !== this._requestSeq) return;
      this.setData({ error: error.message || (isSearch ? "搜索失败" : "加载失败") });
    } finally {
      if (seq === this._requestSeq) {
        this.setData({ loading: false, loadingMore: false });
      }
    }
  },

  openChild(event) {
    const id = event.currentTarget.dataset.id;
    if (!id) return;
    wx.navigateTo({ url: buildCategoryPageUrl(id) });
  },

  shareCard() {
    return buildCategoryShare(
      this.data.categoryId,
      this.data.title,
      this.data.posts
    );
  },

  onShareAppMessage() {
    return this.shareCard().appMessage;
  },

  onShareTimeline() {
    return this.shareCard().timeline;
  }
});
