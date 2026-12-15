const test = require("node:test");
const assert = require("node:assert/strict");
const appPath = require.resolve("../app");

test("startup initializes the production cloud environment", () => {
  const previousApp = global.App;
  const previousWx = global.wx;
  let initOptions;
  let definition;

  global.App = value => {
    definition = value;
  };
  global.wx = {
    cloud: {
      init(options) {
        initOptions = options;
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

    assert.deepEqual(initOptions, {
      env: "prod-d9g9ubel05ab9e1da",
      traceUser: false
    });
    assert.equal(runtime.globalData.startupError, "");
    assert.ok(runtime.globalData.client);
  } finally {
    global.App = previousApp;
    global.wx = previousWx;
    delete require.cache[appPath];
  }
});

test("missing cloud support reports a startup error without throwing", () => {
  const previousApp = global.App;
  const previousWx = global.wx;
  let definition;

  global.App = value => {
    definition = value;
  };
  global.wx = {};

  try {
    delete require.cache[appPath];
    require("../app");
    const runtime = {
      globalData: Object.assign({}, definition.globalData)
    };
    definition.onLaunch.call(runtime);

    assert.match(runtime.globalData.startupError, /基础库过低/);
    assert.throws(
      () => definition.getClient.call(runtime),
      /基础库过低/
    );
  } finally {
    global.App = previousApp;
    global.wx = previousWx;
    delete require.cache[appPath];
  }
});
