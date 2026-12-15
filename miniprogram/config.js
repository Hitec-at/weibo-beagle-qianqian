const CLOUD_ENV = "prod-d9g9ubel05ab9e1da";

const SERVICE_NAMES = Object.freeze({
  test: "weibo-api-test",
  production: "weibo-api"
});

const ENV_VERSION_SERVICES = Object.freeze({
  develop: SERVICE_NAMES.test,
  trial: SERVICE_NAMES.test,
  release: SERVICE_NAMES.production
});

const sharedConfig = {
  cloudEnv: CLOUD_ENV,
  apiPrefix: "/api/v1",
  pageSize: 20,
  requestTimeout: 15000
};

function resolveRuntimeConfig(wxApi) {
  if (!wxApi || typeof wxApi.getAccountInfoSync !== "function") {
    throw new Error("无法识别小程序运行环境，已停止连接后端");
  }

  let accountInfo;
  try {
    accountInfo = wxApi.getAccountInfoSync();
  } catch (error) {
    throw new Error("无法识别小程序运行环境，已停止连接后端");
  }

  const envVersion = accountInfo
    && accountInfo.miniProgram
    && accountInfo.miniProgram.envVersion;
  if (!Object.prototype.hasOwnProperty.call(ENV_VERSION_SERVICES, envVersion)) {
    throw new Error("无法识别小程序运行环境，已停止连接后端");
  }

  return Object.assign({}, sharedConfig, {
    serviceName: ENV_VERSION_SERVICES[envVersion]
  });
}

module.exports = Object.assign({}, sharedConfig, {
  resolveRuntimeConfig
});
