const app = getApp();
const {
  buildCategoryPageUrl,
  visibleCategories
} = require("../../utils/catalog");

Page({
  data: {
    loading: true,
    error: "",
    categories: []
  },

  onLoad() {
    this.load();
  },

  onPullDownRefresh() {
    this.load().finally(() => wx.stopPullDownRefresh());
  },

  async load() {
    this.setData({ loading: true, error: "" });
    try {
      const data = await app.getClient().requestData("/categories");
      this.setData({
        categories: visibleCategories(data.categories || [])
      });
    } catch (error) {
      this.setData({
        error: error.message || "加载失败",
        categories: []
      });
    } finally {
      this.setData({ loading: false });
    }
  },

  openCategory(event) {
    const id = event.currentTarget.dataset.id;
    if (!id) return;
    wx.navigateTo({ url: buildCategoryPageUrl(id) });
  }
});
