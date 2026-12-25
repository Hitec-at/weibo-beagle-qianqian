const test = require("node:test");
const assert = require("node:assert/strict");
const {
  buildCategoryPageUrl,
  buildListRequest,
  buildSearchPageUrl,
  buildSearchRequest,
  decodeOption,
  findCategory,
  normaliseFeaturedItems,
  resolveCategoryId,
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
    name: "i钱创作",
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
        id: "meme:cunzhang",
        name: "钱田村故事",
        visible: true,
        order: 6,
        count: 1
      },
      {
        id: "alias:cunzhang",
        name: "村长",
        visible: true,
        order: 7,
        count: 1
      },
      {
        id: "alias:yang-qianqian",
        name: "杨钱钱",
        visible: true,
        order: 8,
        count: 1
      },
      {
        id: "alias:lao-zhu",
        name: "老猪",
        visible: true,
        order: 9,
        count: 1
      },
      {
        id: "alias:hua-zhu",
        name: "花猪",
        visible: true,
        order: 10,
        count: 1
      },
      {
        id: "alias:gonggong",
        name: "公公",
        visible: true,
        order: 11,
        count: 1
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
    [
      "meme:pangzhuazhua",
      "meme:cunzhang",
      "alias:cunzhang",
      "alias:yang-qianqian",
      "alias:lao-zhu",
      "alias:hua-zhu",
      "alias:gonggong"
    ]
  );
});

test("findCategory resolves direct children and the legacy roster link", () => {
  assert.equal(findCategory(categories, "memes").node.name, "N宗罪");
  assert.equal(findCategory(categories, "meme:chongni").node.name, "比格之家");
  const nested = findCategory(categories, "meme:chishi");
  assert.equal(nested.node.name, "吃屎");
  assert.equal(nested.parent.id, "memes");
  const direct = findCategory(categories, "alias:cunzhang");
  assert.equal(direct.node.name, "村长");
  assert.equal(direct.parent.id, "fan-memes");
  assert.equal(resolveCategoryId("qiancun-huaming"), "fan-memes");
  assert.equal(findCategory(categories, "qiancun-huaming").node.id, "fan-memes");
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

test("featured items keep server order and support images and videos", () => {
  const result = normaliseFeaturedItems(
    [
      {
        id: "1",
        text: "",
        featured_media: {
          type: "video",
          source: 0,
          video_index: 1,
          poster: "video-poster.jpg"
        }
      },
      {
        id: "2",
        featured_media: {
          type: "image",
          thumb: "a-thumb.jpg",
          url: "a.jpg"
        },
        text: "第一张",
        counts: { likes: 9 }
      },
      {
        id: "2",
        featured_media: { type: "image", url: "duplicate.jpg" }
      },
      { id: "3", featured_media: { type: "image" }, text: "没有媒体" },
      {
        id: "4",
        featured_media: { type: "image", url: "b.jpg" },
        text: "第二张"
      }
    ],
    5
  );

  assert.deepEqual(result.map(item => item.id), ["1", "2", "4"]);
  assert.equal(result[0].type, "video");
  assert.equal(result[0].image, "video-poster.jpg");
  assert.equal(result[0].caption, "精选微博");
  assert.equal(result[0].media.video_index, 1);
  assert.equal(result[1].type, "image");
  assert.equal(result[1].image, "a.jpg");
  assert.equal(result[1].placeholder, "a-thumb.jpg");
  assert.equal(result[1].likes, 9);
  assert.equal(result[2].image, "b.jpg");
});
