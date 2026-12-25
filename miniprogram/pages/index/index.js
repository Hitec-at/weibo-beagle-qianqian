const app = getApp();
const {
  buildCategoryPageUrl,
  buildSearchPageUrl,
  normaliseFeaturedItems,
  visibleCategories
} = require("../../utils/catalog");
const {
  buildHomeShare,
  enableShareMenu
} = require("../../utils/share");

function formatChineseDate(value) {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(value || ""));
  if (!match) return "";
  return match[1] + "年" + Number(match[2]) + "月" + Number(match[3]) + "日";
}

function buildTimeRangeText(timeRange) {
  const range = timeRange || {};
  const min = formatChineseDate(range.min_date || range.min_text);
  const max = formatChineseDate(range.max_date || range.max_text);
  if (!min || !max) return "暂无收录内容";
  return "内容收录：" + min + " 至 " + max;
}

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
    timeRangeText: "暂无收录内容",
    carouselIndex: 0,
    videoPlayingIndex: -1
  },

  onLoad() {
    enableShareMenu();
    return this.refresh();
  },

  onPullDownRefresh() {
    this.refresh().finally(() => wx.stopPullDownRefresh());
  },

  onHide() {
    this._stopFeaturedVideos();
  },

  onUnload() {
    this._stopFeaturedVideos();
  },

  async refresh() {
    this.setData({ loading: true, error: "" });
    this._stopFeaturedVideos();
    try {
      const client = app.getClient();
      const [bootstrap, featured] = await Promise.all([
        client.requestData("/bootstrap"),
        client
          .requestData("/featured")
          .catch(() => ({ source: "empty", items: [] }))
      ]);
      this.setData({
        categories: visibleCategories(bootstrap.categories || []),
        carousel: normaliseFeaturedItems(
          (featured && featured.items) || [],
          5
        ),
        carouselIndex: 0,
        videoPlayingIndex: -1,
        notice: bootstrap.notice || "",
        timeRangeText: buildTimeRangeText(bootstrap.time_range),
        searchError: ""
      });
    } catch (error) {
      this.setData({
        error: error.message || "加载失败",
        categories: [],
        carousel: [],
        carouselIndex: 0,
        videoPlayingIndex: -1,
        timeRangeText: "暂无收录内容"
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

  shareCard() {
    const carousel = this.data.carousel || [];
    const current =
      carousel[this.data.carouselIndex] || carousel[0] || {};
    return buildHomeShare(current);
  },

  onShareAppMessage() {
    return this.shareCard().appMessage;
  },

  onShareTimeline() {
    return this.shareCard().timeline;
  },

  onCarouselChange(event) {
    const total = this.data.carousel.length;
    if (!total) return;
    const current = Number(event.detail.current) || 0;
    this._stopFeaturedVideos({
      carouselIndex: Math.min(Math.max(0, current), total - 1)
    });
  },

  _stopFeaturedVideos(extra) {
    this._featuredVideoGeneration =
      Number(this._featuredVideoGeneration || 0) + 1;
    const carousel = this.data.carousel.map(item =>
      Object.assign({}, item, {
        videoUrl: "",
        videoLoading: false
      })
    );
    this.setData(
      Object.assign(
        {
          carousel,
          videoPlayingIndex: -1
        },
        extra || {}
      )
    );
  },

  async playFeaturedVideo(event) {
    const index = Number(event.currentTarget.dataset.index);
    const item = this.data.carousel[index];
    if (!item || item.type !== "video" || item.videoLoading) return;
    this._stopFeaturedVideos();
    const generation = this._featuredVideoGeneration;
    const loading = this.data.carousel.map((entry, entryIndex) =>
      entryIndex === index
        ? Object.assign({}, entry, { videoLoading: true })
        : entry
    );
    this.setData({
      carousel: loading,
      videoPlayingIndex: index
    });
    try {
      const data = await app.getClient().requestData(
        "/posts/" + encodeURIComponent(item.id) + "/video",
        {
          source: item.media.source || 0,
          video_index: item.media.video_index || 0
        }
      );
      const url = String((data && data.url) || "").trim();
      if (!url) throw new Error("视频地址为空");
      if (generation !== this._featuredVideoGeneration) return;
      const carousel = this.data.carousel.map((entry, entryIndex) =>
        entryIndex === index
          ? Object.assign({}, entry, {
              videoLoading: false,
              videoUrl: url
            })
          : entry
      );
      this.setData({
        carousel,
        videoPlayingIndex: index
      });
    } catch (error) {
      if (generation !== this._featuredVideoGeneration) return;
      this._stopFeaturedVideos();
      if (typeof wx !== "undefined" && wx.showToast) {
        wx.showToast({ title: "视频加载失败", icon: "none" });
      }
    }
  },

  stopFeaturedVideo() {
    this._stopFeaturedVideos();
  },

  noop() {
    // 阻止点击视频或关闭按钮时冒泡到卡片其他区域。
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
