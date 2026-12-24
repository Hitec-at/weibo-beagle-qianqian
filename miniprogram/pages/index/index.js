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
    searching: false,
    searchFocus: false,
    searchQuery: "",
    notice: "",
    carouselIndex: 0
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
      this.setData({
        categories: visibleCategories(bootstrap.categories || []),
        carousel: selectFeaturedImages(
          (featured && featured.items) || [],
          5
        ),
        carouselIndex: 0,
        notice: bootstrap.notice || "",
        searchError: ""
      });
    } catch (error) {
      this.setData({
        error: error.message || "加载失败",
        categories: [],
        carousel: [],
        carouselIndex: 0
      });
    } finally {
      this.setData({ loading: false });
    }
  },

  openDetail(event) {
    const id = event.currentTarget.dataset.id;
    if (!id) return;
    wx.navigateTo({
      url: "/pages/detail/detail?id=" + encodeURIComponent(id)
    });
  },

  onCarouselChange(event) {
    const total = this.data.carousel.length;
    if (!total) return;
    const current = Number(event.detail.current) || 0;
    this.setData({
      carouselIndex: Math.min(Math.max(0, current), total - 1)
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
