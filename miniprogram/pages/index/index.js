const app = getApp();
const {
  buildCategoryPageUrl,
  buildSearchPageUrl,
  selectFeaturedImages,
  visibleCategories
} = require("../../utils/catalog");

Page({
  data: {
    loading: true,
    error: "",
    searchError: "",
    categories: [],
    carousel: [],
    currentCarousel: 0,
    searching: false,
    searchFocus: false,
    searchQuery: "",
    rangeText: "",
    notice: ""
  },

  onLoad() {
    return this.refresh();
  },

  onPullDownRefresh() {
    this.refresh().finally(() => wx.stopPullDownRefresh());
  },

  async refresh() {
    this.setData({ loading: true, error: "" });
    try {
      const client = app.getClient();
      const [bootstrap, featured] = await Promise.all([
        client.requestData("/bootstrap"),
        client
          .requestData("/posts", {
            feed: "photos",
            page: 1,
            page_size: 10,
            sort: "hot"
          })
          .catch(() => ({ items: [] }))
      ]);
      const range = bootstrap.time_range || {};
      const rangeText = range.min_text
        ? range.min_text + " 至 " + range.max_text
        : "暂无收录微博";
      this.setData({
        categories: visibleCategories(bootstrap.categories || []),
        carousel: selectFeaturedImages(
          (featured && featured.items) || [],
          5
        ),
        currentCarousel: 0,
        rangeText,
        notice: bootstrap.notice || ""
      });
    } catch (error) {
      this.setData({
        error: error.message || "加载失败",
        categories: [],
        carousel: []
      });
    } finally {
      this.setData({ loading: false });
    }
  },

  onCarouselChange(event) {
    this.setData({
      currentCarousel: Number(event.detail.current) || 0
    });
  },

  openDetail(event) {
    const id = event.currentTarget.dataset.id;
    if (!id) return;
    wx.navigateTo({
      url: "/pages/detail/detail?id=" + encodeURIComponent(id)
    });
  },

  openCategory(event) {
    const id = event.currentTarget.dataset.id;
    if (!id) return;
    wx.navigateTo({ url: buildCategoryPageUrl(id) });
  },

  openSearch() {
    this.setData(
      { searching: true, searchFocus: false, searchError: "" },
      () => this.setData({ searchFocus: true })
    );
  },

  closeSearch() {
    this.setData({
      searching: false,
      searchFocus: false,
      searchQuery: "",
      searchError: ""
    });
  },

  onSearchInput(event) {
    this.setData({
      searchQuery: event.detail.value || "",
      searchError: ""
    });
  },

  submitSearch() {
    const query = String(this.data.searchQuery || "").trim();
    if (!query) {
      this.setData({ searchError: "请输入搜索词" });
      return;
    }
    this.setData({
      searching: false,
      searchFocus: false,
      searchQuery: "",
      searchError: ""
    });
    wx.navigateTo({ url: buildSearchPageUrl({ query }) });
  }
});
