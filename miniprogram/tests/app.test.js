const test = require("node:test");
const assert = require("node:assert/strict");
const appPath = require.resolve("../app");

test("unknown runtime environments stop startup before cloud initialization", () => {
  const previousApp = global.App;
  const previousWx = global.wx;
  let initCalled = false;
  let definition;

  global.App = value => {
    definition = value;
  };
  global.wx = {
    getAccountInfoSync() {
      return { miniProgram: { envVersion: "review" } };
    },
    cloud: {
      init() {
        initCalled = true;
      }
    }
  };

  try {
    delete require.cache[appPath];
    require("../app");
    const runtime = {
      globalData: Object.assign({}, definition.globalData)
    };
    definition.onLaunch.call(runtime);

    assert.match(runtime.globalData.startupError, /无法识别小程序运行环境/);
    assert.equal(runtime.globalData.client, null);
    assert.equal(initCalled, false);
    assert.throws(
      () => definition.getClient.call(runtime),
      /无法识别小程序运行环境/
    );
  } finally {
    global.App = previousApp;
    global.wx = previousWx;
    delete require.cache[appPath];
  }
});
