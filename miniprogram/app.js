const config = require("./config");
const { createClient } = require("./utils/api");

App({
  onLaunch() {
    if (!wx.cloud) {
      this.globalData.startupError = "微信基础库过低，请升级到 2.23.0 以上";
      return;
    }

    let runtimeConfig;
    try {
      runtimeConfig = config.resolveRuntimeConfig(wx);
    } catch (error) {
      this.globalData.startupError = error && error.message
        ? error.message
        : "无法识别小程序运行环境，已停止连接后端";
      return;
    }

    this.globalData.client = createClient(wx, runtimeConfig);
    wx.cloud.init({
      env: runtimeConfig.cloudEnv,
      traceUser: false
    });
  },

  getClient() {
    if (this.globalData.startupError) {
      throw new Error(this.globalData.startupError);
    }
    return this.globalData.client;
  },

  globalData: {
    client: null,
    startupError: ""
  }
});
