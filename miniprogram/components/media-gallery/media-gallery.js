const {
  normaliseMedia,
  buildPreview,
  gridClass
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
    previewItems: [],
    previewGridClass: "single",
    viewerVisible: false,
    viewerIndex: 0
  },

  observers: {
    media(media) {
      const items = normaliseMedia({ media });
      const preview = buildPreview(items);
      this.setData({
        items,
        previewItems: preview.items,
        previewGridClass: gridClass(items)
      });
    }
  },

  methods: {
    openViewer(event) {
      this.setData({
        viewerIndex: Number(event.currentTarget.dataset.index) || 0,
        viewerVisible: true
      });
    },

    closeViewer() {
      this.setData({ viewerVisible: false });
    },

    openDetail() {
      this.setData({ viewerVisible: false });
      this.triggerEvent("detail");
    }
  }
});
