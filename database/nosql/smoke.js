const admin = db.getSiblingDB("admin");
admin.auth(process.env.MONGO_INITDB_ROOT_USERNAME, process.env.MONGO_INITDB_ROOT_PASSWORD);
const tourism = db.getSiblingDB(process.env.MONGO_APP_DATABASE);
const runId = process.env.SMOKE_ID;
assert(/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(runId), "Invalid smoke UUID");
const id = ObjectId(runId.replaceAll("-", "").slice(0, 24));
const expiredId = ObjectId(id.toHexString().replace(/^./, c => c === "0" ? "1" : "0"));
const phase = process.env.SMOKE_PHASE;
const reviews = tourism.reviews;
const events = tourism.activity_events;

function expectEqual(actual, expected) {
  if (actual !== expected) throw new Error(`Expected ${expected}, got ${actual}`);
}

function expectInvalid(collection, document) {
  try {
    collection.insertOne(document);
  } catch (error) {
    if (error.code !== 121) throw error;
    return;
  }
  throw new Error("Validator accepted an invalid document in " + collection.getName());
}

function expectIndex(collection, name, key) {
  const index = collection.getIndexes().find(index => index.name === name);
  assert(index, "Missing index " + name);
  expectEqual(JSON.stringify(index.key), JSON.stringify(key));
  return index;
}

function checkMetadata() {
  for (const name of ["reviews", "activity_events"]) {
    const options = tourism.getCollectionInfos({ name })[0].options;
    assert(options.validator.$jsonSchema);
    expectEqual(options.validationLevel, "strict");
    expectEqual(options.validationAction, "error");
  }
  const recent = expectIndex(reviews, "reviews_by_target_recent",
    { target_type: 1, target_id: 1, created_at: -1, _id: -1 });
  assert(!recent.unique);
  const author = expectIndex(reviews, "reviews_by_author_active", { user_id: 1 });
  expectEqual(author.partialFilterExpression.user_id.$type, "string");
  expectIndex(events, "events_by_user_type_recent", { user_id: 1, event_type: 1, created_at: -1 });
  const ttl = expectIndex(events, "events_retention_12_months", { created_at: 1 });
  expectEqual(Number(ttl.expireAfterSeconds), 31536000);
}

if (phase === "cleanup") {
  reviews.deleteOne({ _id: id, target_id: runId });
  events.deleteMany({ _id: { $in: [id, expiredId] }, user_id: runId });
} else {
  assert(["write", "verify"].includes(phase), "Invalid smoke phase");
  checkMetadata();
  if (phase === "write") {
    const now = new Date();
    const review = {
      user_id: runId, target_type: "poi", target_id: runId, rating: NumberInt(5),
      comment: "Milestone smoke test", created_at: now, updated_at: now,
    };
    const view = {
      user_id: runId, event_type: "poi_view", poi_id: runId, created_at: now,
      details: { source: "search", view_duration_s: NumberInt(3) },
    };
    const search = {
      user_id: runId, event_type: "semantic_search", details: { query_text: "smoke test" },
      created_at: new Date(now.getTime() - 366 * 86400000),
    };
    expectInvalid(reviews, { ...review, _id: id, rating: NumberInt(6) });
    expectInvalid(reviews, { ...review, _id: id, created_at: now.toISOString() });
    expectInvalid(reviews, { ...review, _id: id, target_type: "category" });
    const { poi_id, ...viewWithoutPoi } = view;
    expectInvalid(events, { ...viewWithoutPoi, _id: id });
    expectInvalid(events, { ...search, _id: id, poi_id });
    reviews.insertOne({ ...review, _id: id });
    expectEqual(reviews.updateOne({ _id: id }, { $set: { user_id: null } }).modifiedCount, 1);
    events.insertOne({ ...view, _id: id });
    events.insertOne({ ...search, _id: expiredId });
  }

  const recentReviews = reviews.find({ target_type: "poi", target_id: runId })
    .sort({ created_at: -1, _id: -1 }).hint("reviews_by_target_recent").limit(5).toArray();
  expectEqual(recentReviews.length, 1);
  expectEqual(recentReviews[0].user_id, null);
  expectEqual(Number(recentReviews[0].rating), 5);
  const recentViews = events.find({ user_id: runId, event_type: "poi_view" })
    .sort({ created_at: -1 }).hint("events_by_user_type_recent").limit(30).toArray();
  expectEqual(recentViews.length, 1);
  expectEqual(recentViews[0].poi_id, runId);

  if (phase === "verify") {
    const deadline = Date.now() + 90000;
    while (events.findOne({ _id: expiredId, user_id: runId }) && Date.now() < deadline) {
      sleep(1000);
    }
    assert(!events.findOne({ _id: expiredId, user_id: runId }), "TTL probe did not expire");
    assert(events.findOne({ _id: id, user_id: runId }), "TTL removed the recent probe");
  }
  print("MongoDB " + phase + " check passed.");
}
