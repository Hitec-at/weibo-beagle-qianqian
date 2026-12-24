const {
  normaliseMedia,
  buildPreview,
  gridClass,
  gridTileHeight,
  layoutStyle,
  positionLabel,
  singleFrame
} = require("../../utils/media");

function httpsUrl(value) {
  const url = String(value || "").trim();
  if (url.startsWith("//")) return "https:" + url;
  if (url.startsWith("http://")) return "https://" + url.slice(7);
  return url;
}

Component({
  options: {
    styleIsolation: "isolated"
  },

  properties: {
    media: {
      type: Array,
      value: []
    },
    postId: {
      type: String,
      value: ""
    },
    originalUrl: {
      type: String,
      value: ""
    },
    inlineSwipe: {
      type: Boolean,
      value: false
    },
    maxWidthRpx: {
      type: Number,
      value: 702
    }
  },

  data: {
    items: [],
    previewItems: [],
    previewGridClass: "single",
    inlineGallery: false,
    inlineItems: [],
    currentIndex: 0,
    currentLabel: "",
    swiperDots: [],
    layoutStyle: "width:702rpx;height:936rpx;"
  },

  observers: {
    media(media) {
      this._generation = Number(this._generation || 0) + 1;
      this._opening = false;
      this.syncMedia();
    },
    inlineSwipe() {
      this.syncMedia();
    },
    maxWidthRpx() {
      this.syncMedia();
    }
  },

  lifetimes: {
    attached() {
      this._detached = false;
    },
    detached() {
      this._detached = true;
    }
  },

  methods: {
    inlineState(items, requestedIndex) {
      const count = items.length;
      const current = count
        ? Math.min(Math.max(0, Number(requestedIndex) || 0), count - 1)
        : 0;
      return {
        items: items.map((item, index) => ({
          ...item,
          active: index === current
        })),
        label: positionLabel(current, count),
        dots: items.map((item, index) => ({
          key: item.key,
          active: index === current
        }))
      };
    },

    syncMedia() {
      const items = normaliseMedia({
        media: this.properties.media
      });
      const preview = buildPreview(items);
      const previewGridClass = gridClass(items);
      const maxWidth =
        Number(this.properties.maxWidthRpx) || 702;
      const first = items[0] || {};
      const frame = singleFrame(
        first.width,
        first.height,
        maxWidth
      );
      const inlineGallery = Boolean(
        this.properties.inlineSwipe &&
          items.length > 1 &&
          items.every(item => item.type === "image")
      );
      const inline = this.inlineState(items, 0);

      this.setData({
        items,
        previewItems: preview.items,
        previewGridClass,
        inlineGallery,
        inlineItems: inline.items,
        currentIndex: 0,
        currentLabel: inline.label,
        swiperDots: inline.dots,
        layoutStyle:
          previewGridClass === "single"
            ? layoutStyle(frame)
            : "height:" + gridTileHeight(items, maxWidth) + "rpx;"
      });
    },

    setInlineIndex(requestedIndex) {
      const inline = this.inlineState(this.data.items, requestedIndex);
      const currentIndex = inline.dots.findIndex(item => item.active);
      this.setData({
        inlineItems: inline.items,
        currentIndex: Math.max(0, currentIndex),
        currentLabel: inline.label,
        swiperDots: inline.dots
      });
    },

    onSwiperChange(event) {
      this.setInlineIndex(event && event.detail && event.detail.current);
    },

    tapInlineMedia(event) {
      const index = Number(event.currentTarget.dataset.index) || 0;
      if (index !== this.data.currentIndex) {
        this.setInlineIndex(index);
        return;
      }
      this.openMedia(event);
    },

    onImageLoad(event) {
      if (
        this.data.inlineGallery ||
        this.data.previewGridClass !== "single"
      ) {
        return;
      }
      const detail = event.detail || {};
      if (!Number(detail.width) || !Number(detail.height)) return;
      const frame = singleFrame(
        detail.width,
        detail.height,
        this.properties.maxWidthRpx
      );
      this.setData({ layoutStyle: layoutStyle(frame) });
    },

    setOpening(index, opening) {
      const previewItems = this.data.previewItems.map((item, itemIndex) => ({
        ...item,
        opening: itemIndex === index ? opening : false
      }));
      this.setData({ previewItems });
    },

    imagePreview(items, index) {
      const available = items
        .map((item, itemIndex) => ({
          index: itemIndex,
          url: item.url || item.thumb || ""
        }))
        .filter(item => item.url);
      const current = available.find(item => item.index === index);
      if (!current || !wx.previewImage) {
        this.showOpenFailure();
        return;
      }
      wx.previewImage({
        current: current.url,
        urls: available.map(item => item.url),
        showmenu: true
      });
    },

    openMedia(event) {
      const index = Number(event.currentTarget.dataset.index) || 0;
      const items = this.data.items.slice();
      if (!items[index] || this._opening) return;
      if (items.every(item => item.type === "image")) {
        this.imagePreview(items, index);
        return;
      }
      return this.openNativeMedia(items, index);
    },

    async videoSource(item) {
      const postId = this.properties.postId;
      if (!postId) throw new Error("缺少微博标识");
      const data = await getApp()
        .getClient()
        .requestData("/posts/" + encodeURIComponent(postId) + "/video", {
          source: item.source || 0,
          video_index: item.video_index || 0
        });
      const url = String((data && data.url) || "").trim();
      if (!url) throw new Error("视频地址为空");
      return {
        url,
        poster:
          httpsUrl(item.poster) ||
          httpsUrl(data && data.poster) ||
          httpsUrl(item.thumb)
      };
    },

    async previewSource(item, index) {
      if (item.type === "image") {
        const url = item.url || item.thumb || "";
        return url
          ? { index, source: { url, type: "image" } }
          : { index, error: new Error("图片地址为空") };
      }
      try {
        const video = await this.videoSource(item);
        return {
          index,
          source: {
            url: video.url,
            type: "video",
            poster: video.poster
          }
        };
      } catch (error) {
        return { index, error };
      }
    },

    async openNativeMedia(items, index) {
      const generation = Number(this._generation || 0);
      this._opening = true;
      this.setOpening(index, true);
      try {
        const resolved = await Promise.all(
          items.map((item, itemIndex) => this.previewSource(item, itemIndex))
        );
        if (this._detached || generation !== Number(this._generation || 0)) return;
        const current = resolved.find(item => item.index === index);
        if (!current || !current.source || !wx.previewMedia) {
          this.showOpenFailure();
          return;
        }
        const available = resolved.filter(item => item.source);
        wx.previewMedia({
          sources: available.map(item => item.source),
          current: available.findIndex(item => item.index === index),
          showmenu: true
        });
      } finally {
        if (!this._detached && generation === Number(this._generation || 0)) {
          this._opening = false;
          this.setOpening(index, false);
        }
      }
    },

    showOpenFailure() {
      const originalUrl = this.properties.originalUrl;
      if (!originalUrl || !wx.showModal) {
        if (wx.showToast) {
          wx.showToast({ title: "媒体暂不可用", icon: "none" });
        }
        return;
      }
      wx.showModal({
        title: "媒体暂不可用",
        content: "可以复制原微博链接查看。",
        confirmText: "复制链接",
        cancelText: "关闭",
        success: result => {
          if (result.confirm && wx.setClipboardData) {
            wx.setClipboardData({ data: originalUrl });
          }
        }
      });
    }
  }
});
