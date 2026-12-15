const {
  normaliseMedia,
  positionLabel
} = require("../../utils/media");

Component({
  options: {
    styleIsolation: "isolated"
  },

  properties: {
    media: {
      type: Array,
      value: []
    },
    currentIndex: {
      type: Number,
      value: 0
    },
    postId: {
      type: String,
      value: ""
    },
    originalUrl: {
      type: String,
      value: ""
    },
    showDetail: {
      type: Boolean,
      value: true
    }
  },

  data: {
    items: [],
    activeIndex: 0,
    currentLabel: "",
    activeOrigin: "self"
  },

  observers: {
    "media, currentIndex": function (media, currentIndex) {
      this.syncItems(media, currentIndex);
    }
  },

  lifetimes: {
    attached() {
      this._detached = false;
    },
    detached() {
      this._detached = true;
      this.pauseVideo(this.data.activeIndex);
    }
  },

  methods: {
    syncItems(media, currentIndex) {
      const items = normaliseMedia({ media }).map(item => ({
        ...item,
        resolvedUrl: "",
        loading: false,
        error: ""
      }));
      const requested = Number(currentIndex) || 0;
      const activeIndex = Math.min(Math.max(requested, 0), Math.max(items.length - 1, 0));
      const active = items[activeIndex] || {};
      this.setData({
        items,
        activeIndex,
        currentLabel: positionLabel(activeIndex, items.length),
        activeOrigin: active.origin || "self"
      });
    },

    noop() {},

    videoId(index) {
      return "viewer-video-" + index;
    },

    startVideo(index) {
      const item = this.data.items[index];
      if (!item || item.type !== "video" || !item.resolvedUrl) return;
      const context = wx.createVideoContext(this.videoId(index), this);
      if (context && typeof context.play === "function") context.play();
    },

    pauseVideo(index) {
      if (index === undefined || index === null || index < 0) return;
      const item = this.data.items[index];
      if (!item || item.type !== "video" || !item.resolvedUrl) return;
      const context = wx.createVideoContext(this.videoId(index), this);
      if (context && typeof context.pause === "function") context.pause();
    },

    onSwiperChange(event) {
      const previous = this.data.activeIndex;
      const next = Number(event.detail.current) || 0;
      if (next !== previous) this.pauseVideo(previous);
      const active = this.data.items[next] || {};
      this.setData({
        activeIndex: next,
        currentLabel: positionLabel(next, this.data.items.length),
        activeOrigin: active.origin || "self"
      });
    },

    onVideoTap(event) {
      const index = Number(event.currentTarget.dataset.index);
      this.playVideo(index);
    },

    playVideo(index) {
      const item = this.data.items[index];
      if (!item || item.type !== "video" || item.loading) return;
      if (item.resolvedUrl) {
        this.startVideo(index);
        return;
      }
      const postId = this.properties.postId;
      if (!postId) {
        this.setItemError(index, "缺少微博标识，无法播放");
        return;
      }
      this.setData({
        ["items[" + index + "].loading"]: true,
        ["items[" + index + "].error"]: ""
      });
      getApp()
        .getClient()
        .requestData("/posts/" + encodeURIComponent(postId) + "/video", {
          source: item.source || 0,
          video_index: item.video_index || 0
        })
        .then(data => {
          if (this._detached) return;
          this.setData(
            {
              ["items[" + index + "].resolvedUrl"]: data.url,
              ["items[" + index + "].loading"]: false,
              ["items[" + index + "].error"]: ""
            },
            () => {
              if (!this._detached && this.data.activeIndex === index) {
                this.startVideo(index);
              }
            }
          );
        })
        .catch(error => {
          if (this._detached) return;
          this.setItemError(
            index,
            (error.message || "视频暂不可用") + "，可复制原微博链接查看"
          );
        });
    },

    setItemError(index, message) {
      this.setData({
        ["items[" + index + "].loading"]: false,
        ["items[" + index + "].resolvedUrl"]: "",
        ["items[" + index + "].error"]: message
      });
    },

    onVideoError(event) {
      const index = Number(event.currentTarget.dataset.index);
      this.setItemError(index, "视频加载失败，可复制原微博链接查看");
    },

    previewImage(event) {
      const index = Number(event.currentTarget.dataset.index);
      const current = this.data.items[index] || {};
      const urls = this.data.items
        .filter(item => item.type === "image")
        .map(item => item.url || item.thumb)
        .filter(Boolean);
      if (!urls.length) return;
      wx.previewImage({
        current: current.url || current.thumb,
        urls
      });
    },

    copyOriginal() {
      if (!this.properties.originalUrl) return;
      wx.setClipboardData({ data: this.properties.originalUrl });
    },

    close() {
      this.pauseVideo(this.data.activeIndex);
      this.triggerEvent("close");
    },

    visitDetail() {
      this.pauseVideo(this.data.activeIndex);
      this.triggerEvent("detail");
    }
  }
});
