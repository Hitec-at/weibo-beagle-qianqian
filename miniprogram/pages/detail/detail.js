const app = getApp();
const { normaliseMedia } = require("../../utils/media");
const {
  buildDetailShare,
  enableShareMenu
} = require("../../utils/share");

Page({
  data: {
    id: "",
    post: null,
    loading: true,
    error: "",
    media: [],
    textExpanded: true,
    isLongText: false
  },

  onLoad(options) {
    enableShareMenu();
    this.setData({ id: options.id || "" });
    this.load();
  },

  async load() {
    this.setData({ loading: true, error: "" });
    try {
      const post = await app.getClient().requestData(
        "/posts/" + encodeURIComponent(this.data.id)
      );
      const isLongText = Boolean(
        post.is_long_text ||
          (post.text_preview && post.text.length > post.text_preview.length)
      );
      this.setData({
        post,
        media: normaliseMedia(post),
        isLongText,
        textExpanded: !isLongText
      });
    } catch (error) {
      this.setData({ error: error.message || "加载失败" });
    } finally {
      this.setData({ loading: false });
    }
  },

  toggleText() {
    if (!this.data.isLongText) return;
    this.setData({ textExpanded: !this.data.textExpanded });
  },

  copyOriginal() {
    if (!this.data.post || !this.data.post.original_url) return;
    wx.setClipboardData({ data: this.data.post.original_url });
  },

  shareCard() {
    const post = this.data.post || { id: this.data.id };
    return buildDetailShare(post, this.data.media);
  },

  onShareAppMessage() {
    return this.shareCard().appMessage;
  },

  onShareTimeline() {
    return this.shareCard().timeline;
  }
});
