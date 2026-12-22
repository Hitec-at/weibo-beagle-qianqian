const test = require("node:test");
const assert = require("node:assert/strict");
const {
  buildCategoryPageUrl,
  buildListRequest,
  buildSearchPageUrl,
  buildSearchRequest,
  decodeOption,
  findCategory,
  selectFeaturedImages,
  visibleCategories
} = require("../utils/catalog");

const categories = [
  {
    id: "memes",
    name: "N宗罪",
    visible: true,
    order: 10,
    count: 8,
    children: [
      {
        id: "meme:chishi",
        name: "吃屎",
        visible: true,
        order: 2,
        count: 3
      }
    ]
  },
  {
    id: "fan-memes",
    name: "钱钱花名册",
    visible: true,
    order: 20,
    count: 2,
    children: [
      {
        id: "meme:pangzhuazhua",
        name: "胖爪爪",
        visible: true,
        order: 5,
        count: 2
      },
      {
        id: "qiancun-huaming",
        kind: "group",
        name: "钱村花名",
        visible: true,
        order: 7,
        count: 1,
        children: [
          {
            id: "alias:cunzhang",
            name: "村长",
            visible: true,
            order: 1,
            count: 1
          }
        ]
      }
    ]
  },
  {
    id: "meme:chongni",
    name: "比格之家",
    visible: true,
    order: 30,
    count: 3,
    children: []
  },
  {
    id: "mengqian-interactions",
    name: "萌钱互动",
    visible: true,
    order: 40,
    count: 2,
    children: []
  }
];

test("visibleCategories keeps backend order and visible entries only", () => {
  const items = visibleCategories([
    { id: "hidden", name: "隐藏", visible: false, order: 0 },
    categories[2],
    categories[1],
    categories[0],
    categories[3]
  ]);

  assert.deepEqual(
    items.map(item => item.id),
    ["memes", "fan-memes", "meme:chongni", "mengqian-interactions"]
  );
  assert.equal(Object.prototype.hasOwnProperty.call(items[0], "mark"), false);
  assert.equal(Object.prototype.hasOwnProperty.call(items[0].children[0], "mark"), false);
  assert.deepEqual(items[0].children.map(item => item.id), ["meme:chishi"]);
  assert.deepEqual(
    items[1].children.map(item => item.id),
    ["meme:pangzhuazhua", "qiancun-huaming"]
  );
  assert.equal(items[1].children[1].children[0].id, "alias:cunzhang");
});

test("findCategory resolves root, nested and third-level scopes", () => {
  assert.equal(findCategory(categories, "memes").node.name, "N宗罪");
  assert.equal(findCategory(categories, "meme:chongni").node.name, "比格之家");
  const nested = findCategory(categories, "meme:chishi");
  assert.equal(nested.node.name, "吃屎");
  assert.equal(nested.parent.id, "memes");
  const deep = findCategory(categories, "alias:cunzhang");
  assert.equal(deep.node.name, "村长");
  assert.equal(deep.parent.id, "qiancun-huaming");
  assert.equal(findCategory(categories, "missing"), null);
});

test("list requests use hot by default and carry an explicit category scope", () => {
  assert.deepEqual(buildListRequest({ category: "memes", sort: "earliest" }), {
    path: "/posts",
    data: {
      feed: "home",
      page: 1,
      page_size: 20,
      sort: "earliest",
      category: "memes"
    }
  });
  assert.equal(buildListRequest({ category: "memes" }).data.sort, "hot");
});

test("search requests default to relevance and only send category when scoped", () => {
  assert.deepEqual(buildSearchRequest({ query: " 垃圾桶 " }), {
    path: "/search",
    data: {
      q: "垃圾桶",
      page: 1,
      page_size: 20,
      sort: "relevance"
    }
  });

  const scoped = buildSearchRequest({
    query: "纸尿裤",
    category: "meme:chishi",
    sort: "latest"
  });
  assert.equal(scoped.data.category, "meme:chishi");
  assert.equal(scoped.data.sort, "latest");
});

test("search page URLs carry query and category scope without losing encoding", () => {
  const url = buildSearchPageUrl({
    query: "纸尿裤 偷吃",
    category: "meme:chishi",
    scopeName: "吃屎"
  });
  assert.match(url, /^\/pages\/search\/search\?/);
  assert.match(url, /q=%E7%BA%B8%E5%B0%BF%E8%A3%A4%20%E5%81%B7%E5%90%83/);
  assert.match(url, /category=meme%3Achishi/);
  assert.match(url, /scopeName=%E5%90%83%E5%B1%8E/);
  assert.match(buildCategoryPageUrl("mengqian-interactions"), /^\/pages\/category\/category\?category=/);
  assert.equal(decodeOption("meme%3Achishi"), "meme:chishi");
});

test("featured images ignore videos, empty images and duplicate posts", () => {
  const result = selectFeaturedImages(
    [
      { id: "1", is_video: true, pics: [{ thumb: "video.jpg" }] },
      {
        id: "2",
        is_video: false,
        pics: [{ thumb: "a-thumb.jpg", url: "a.jpg" }],
        text: "第一张",
        counts: { likes: 9 }
      },
      { id: "2", is_video: false, pics: [{ thumb: "duplicate.jpg" }] },
      { id: "3", is_video: false, pics: [], text: "没有图" },
      { id: "4", is_video: false, pics: [{ url: "b.jpg" }], text: "第二张" }
    ],
    5
  );

  assert.deepEqual(result.map(item => item.id), ["2", "4"]);
  assert.equal(result[0].image, "a.jpg");
  assert.equal(result[0].placeholder, "a-thumb.jpg");
  assert.equal(result[0].likes, 9);
  assert.equal(result[1].image, "b.jpg");
  assert.equal(result[1].placeholder, "b.jpg");
});
