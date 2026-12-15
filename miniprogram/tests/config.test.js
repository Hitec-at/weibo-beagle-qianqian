const test = require("node:test");
const assert = require("node:assert/strict");
const config = require("../config");

test("all miniapp versions use the production read-only service", () => {
  assert.equal(config.cloudEnv, "prod-d9g9ubel05ab9e1da");
  assert.equal(config.serviceName, "weibo-api");
  assert.equal(config.apiPrefix, "/api/v1");
  assert.equal(config.serviceName.includes("test"), false);
});
