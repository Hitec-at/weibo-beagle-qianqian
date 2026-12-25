const app = getApp();
const {
  SEARCH_SORTS,
  buildSearchRequest,
  decodeOption
} = require("../../utils/catalog");
const {
  buildSearchShare,
  enableShareMenu
} = require("../../utils/share");

Page({
  data: {
    query: "",
    scope: "",
    scopeName: "",
    scopeText: "全站搜索",
    inputFocus: true,
    searched: false,
    sort: "relevance",
    sorts: SEARCH_SORTS,
    posts: [],
    total: 0,
    page: 1,
    hasMore: false,
    loading: false,
    error: ""
  },

  onLoad(options) {
    enableShareMenu();
    const params = options || {};
    const query = decodeOption(params.q || "").trim();
    const scope = decodeOption(params.category || params.scope || "");
    const scopeName = decodeOption(params.scopeName || "");
    this.setData({
      query,
      scope,
      scopeName,
      scopeText: scopeName ? "范围：" + scopeName : (scope ? "当前分类" : "全站搜索"),
      inputFocus: !query
    });
    wx.setNavigationBarTitle({
      title: scope ? "分类内搜索" : "搜索微博"
    });
    if (query) {
      return this.load(1, false);
    }
  },

  onInput(event) {
    this.setData({
      query: event.detail.value || "",
      error: ""
    });
  },

  onSearch() {
    const query = String(this.data.query || "").trim();
    if (!query) {
      this.setData({
        error: "请输入搜索词",
        searched: false,
        posts: [],
        total: 0
      });
      return;
    }
    this.setData({
      query,
      sort: "relevance",
      error: "",
      inputFocus: false
    });
    return this.load(1, false);
  },

  changeSort(event) {
    const sort = event.currentTarget.dataset.sort;
    if (sort === this.data.sort) return;
    this.setData({ sort });
    if (this.data.searched) return this.load(1, false);
  },

  onReachBottom() {
    if (!this.data.hasMore || this.data.loading || !this.data.searched) return;
    this.load(this.data.page + 1, true);
  },

  async load(page, append) {
    const request = buildSearchRequest({
      query: this.data.query,
      category: this.data.scope,
      sort: this.data.sort,
      page,
      pageSize: 20
    });
    this.setData({
      loading: true,
      error: "",
      posts: append ? this.data.posts : [],
      total: append ? this.data.total : 0,
      hasMore: append ? this.data.hasMore : false
    });
    try {
      const data = await app.getClient().requestData(request.path, request.data);
      const nextPosts = append ? this.data.posts.concat(data.items || []) : (data.items || []);
      this.setData({
        posts: nextPosts,
        total: Number(data.total || 0),
        page: Number(data.page || page),
        hasMore: Boolean(data.has_more),
        searched: true,
        sorts: Array.isArray(data.sorts) && data.sorts.length
          ? data.sorts
          : SEARCH_SORTS
      });
    } catch (error) {
      this.setData({ error: error.message || "搜索失败" });
    } finally {
      this.setData({ loading: false });
    }
  },

  shareCard() {
    return buildSearchShare(
      {
        query: this.data.query,
        category: this.data.scope,
        scopeName: this.data.scopeName
      },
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
