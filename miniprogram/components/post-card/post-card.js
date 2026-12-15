const { normaliseMedia } = require("../../utils/media");

Component({
  options: {
    styleIsolation: "isolated"
  },

  properties: {
    post: {
      type: Object,
      value: {},
      observer: "syncPost"
    }
  },

  data: {
    media: [],
    displayText: "",
    isTruncated: false,
    badges: []
  },

  methods: {
    syncPost(post) {
      const value = post || {};
      const text = String(value.text || "");
      const isTruncated = Boolean(value.truncated && text);
      this.setData({
        media: normaliseMedia(value),
        displayText: text + (isTruncated ? "…" : ""),
        isTruncated,
        badges: Array.isArray(value.badges) ? value.badges : []
      });
    },

    noop() {},

    openDetail() {
      const id = this.properties.post && this.properties.post.id;
      if (!id) return;
      wx.navigateTo({
        url: "/pages/detail/detail?id=" + encodeURIComponent(id)
      });
    },

    openDetailFromMedia() {
      this.openDetail();
    }
  }
});
