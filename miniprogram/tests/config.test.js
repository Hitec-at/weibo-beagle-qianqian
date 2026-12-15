const test = require("node:test");
const assert = require("node:assert/strict");
const configModule = require("../config");
const { resolveRuntimeConfig } = configModule;

function wxWithAccountInfo(accountInfo) {
  return {
    getAccountInfoSync() {
      return accountInfo;
    }
  };
}

test("the module does not expose a default production service", () => {
  assert.equal(configModule.serviceName, undefined);
});

test("develop builds use the test service", () => {
  const config = resolveRuntimeConfig(wxWithAccountInfo({
    miniProgram: { envVersion: "develop" }
  }));

  assert.equal(config.cloudEnv, "prod-d9g9ubel05ab9e1da");
  assert.equal(config.serviceName, "weibo-api-test");
  assert.equal(config.apiPrefix, "/api/v1");
});

test("trial builds use the test service", () => {
  const config = resolveRuntimeConfig(wxWithAccountInfo({
    miniProgram: { envVersion: "trial" }
  }));

  assert.equal(config.serviceName, "weibo-api-test");
});

test("release builds use the production service", () => {
  const config = resolveRuntimeConfig(wxWithAccountInfo({
    miniProgram: { envVersion: "release" }
  }));

  assert.equal(config.serviceName, "weibo-api");
});

test("missing account information fails closed", () => {
  assert.throws(
    () => resolveRuntimeConfig({}),
    /无法识别小程序运行环境/
  );
});

test("account information errors fail closed", () => {
  const wxApi = {
    getAccountInfoSync() {
      throw new Error("unavailable");
    }
  };

  assert.throws(
    () => resolveRuntimeConfig(wxApi),
    /无法识别小程序运行环境/
  );
});

test("unknown runtime environments fail closed", () => {
  for (const accountInfo of [
    {},
    { miniProgram: {} },
    { miniProgram: { envVersion: "review" } }
  ]) {
    assert.throws(
      () => resolveRuntimeConfig(wxWithAccountInfo(accountInfo)),
      /无法识别小程序运行环境/
    );
  }
});
